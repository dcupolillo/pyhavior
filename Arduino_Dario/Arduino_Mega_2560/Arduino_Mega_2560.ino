// ============================================================================
//                         Arduino Serial Controller
// ============================================================================

// Generic, pin-addressed serial controller for AVR Arduino boards
// (Mega 2560, Uno, Nano, ...). The board's own core defines how many pins it
// has and which are analog, so the same sketch runs on all of them.
// The sketch is device-agnostic (pump, shocker, LEDs, ...).
// Pin configuration, and which pins exist on the selected board, is governed
// upstream by the Python controller.

// ____________________________________________________________________
// Command format and description
// ____________________________________________________________________

// Commands are made of 4 fields: type, pin, value, optional parameters.
// Each command is separated by spaces, line terminated by '\r' or '\n':
//  Missing required fields make the command fail and reply ERR. Optional ones fall back to defaults.
// Each command is parsed and executed independently.

// Type | Description | Value | Optional Parameters
//   W p v [ms]       digital write; p=pin, v=1 -> active level, v=0 -> inactive level;
//                    optional auto-off after ms
//   P p duty [ms]    PWM output, duty 0-255 (PWM pins only)
//   T p freq [ms]    square-wave tone at freq Hz
//   N p lo hi [ms]   "white noise": random tone between lo and hi Hz
//   Q p              stop whatever pin p is doing and set it inactive
//   L p 0|1          set pin p polarity (1 = active-low)
//   D p ms           default hard-stop for pin p (0 = none)
//   A p thr dir      watch analog input p, given by its pin number (e.g. 54-69
//                    for A0-A15 on a Mega, 14-19 for A0-A5 on an Uno);
//                    dir=1 -> active when reading < thr, dir=0 -> active when
//                    reading > thr; thr=0 disables the watch
//   V 0|1            verbose: reply "OK" to every accepted command (default 0)
//   R                stop all outputs and clear all sensor watches
//                    (polarity and default hard-stops are kept)
//
// Replies: "READY" after boot, "ERR" for any rejected command (always),
//          "OK" for accepted commands (only if verbose).
// Events:  "E <pin> 1" / "E <pin> 0" when a watched analog pin becomes
//          active / inactive.

// ____________________________________________________________________
// Board-specific configuration and constants
// ____________________________________________________________________

const unsigned long BAUD = 9600;

const uint8_t FIRST_PIN = 2;                         // 0/1 are the USB serial lines
const uint8_t LAST_PIN = NUM_DIGITAL_PINS - 1;       // includes the analog inputs

const uint8_t N_PINS = NUM_DIGITAL_PINS;

const uint8_t N_ANALOG = NUM_ANALOG_INPUTS;
const uint8_t BUF_LEN = 40;

const unsigned long EVENT_INTERVAL_MS = 500;   // minimal time between "active" events per sensor
const unsigned long NOISE_STEP_MS = 20;        // how often white noise changes frequency

const uint8_t N_ARGS = 4;

// No pin has a built-in meaning: Python configures polarity (L), hard-stops (D)
// and sensors (A) after READY. Until then every pin is a floating input, so
// active-low lines (e.g. the shocker) need an external pull-up resistor to stay
// inactive while the board resets.

// ____________________________________________________________________
// State of pins and watches
// ____________________________________________________________________

// class representing the state of a digital output pin
struct OutPin {
  bool is_out;               // pinMode(OUTPUT) already applied
  bool active_low;
  bool toning;
  bool timed;
  unsigned long default_timeout;
  unsigned long started;
  unsigned long duration;
};

// class representing the state of an analog watch pin
struct Watch {
  bool enabled;
  bool active;
  bool below;                // true: active when reading < threshold
  int threshold;
  unsigned long last_active;
};

// State of all digital output pins and analog watches.
OutPin outs[N_PINS];
Watch watches[N_ANALOG];

// Pin currently generating white noise, and its frequency range
int16_t noise_pin = -1;
long noise_lo = 600;
long noise_hi = 1000;
unsigned long last_noise = 0;

bool verbose = false;

char buf[BUF_LEN];
uint8_t buf_len = 0;


// ____________________________________________________________________
// Helper functions
// ____________________________________________________________________

// claim(), stopPin(), arm(), resetAll()

bool validOut(long p) { return p >= FIRST_PIN && p <= LAST_PIN; }

// Index (0 = A0) of the analog input with pin number p, or -1 if p is not one.
int8_t analogIndex(long p) {
  for (uint8_t i = 0; i < N_ANALOG; i++) {
    if (analogInputToDigitalPin(i) == p) return i;
  }
  return -1;
}

uint8_t activeLevel(uint8_t p) { return outs[p].active_low ? LOW : HIGH; }
uint8_t inactiveLevel(uint8_t p) { return outs[p].active_low ? HIGH : LOW; }

// Latch the inactive level while the pin is still an input, then switch to
// OUTPUT, so the pin never pulses its active level.

void claim(uint8_t p) {
   // already claimed as output, nothing to do
  if (outs[p].is_out) return;
  
  // Set the pin to its inactive level before switching to output mode
  digitalWrite(p, inactiveLevel(p));
  pinMode(p, OUTPUT);
  outs[p].is_out = true; // mark the pin as configured as output only once
}


// Stop any activity on the pin and return it to its inactive state.

void stopPin(uint8_t p) {
  if (outs[p].toning) {
    noTone(p);
    outs[p].toning = false;
  }
  if (noise_pin == p) noise_pin = -1;
  outs[p].timed = false;
  if (outs[p].is_out) digitalWrite(p, inactiveLevel(p));
}


// Auto-off after ms; falls back to the pin's default hard-stop when ms == 0.
void arm(uint8_t p, long ms) {
  unsigned long d = ms > 0 ? (unsigned long)ms : outs[p].default_timeout;
  outs[p].timed = d > 0;
  outs[p].started = millis();
  outs[p].duration = d;
}

// Reset all pins and watches to their default state.
void resetAll() {
  for (uint8_t p = FIRST_PIN; p <= LAST_PIN; p++) stopPin(p);
  for (uint8_t i = 0; i < N_ANALOG; i++) watches[i] = Watch();
  noise_pin = -1;
}


// ____________________________________________________________________
// Commands
// ____________________________________________________________________

// Handle a command line, parsing the line into op and a[]/n. 
// The first switch handles R V A. The second handles the pin commands L D W P T N Q.
// Returns true if the command was successfully handled, false otherwise.

bool handle(char* line) {
  char* op = strtok(line, " ");
  if (!op) return true;

  long a[N_ARGS] = {0, 0, 0, 0};
  uint8_t n = 0;
  char* tok;
  
  // Parse command arguments into array a[]
  while (n < N_ARGS && (tok = strtok(NULL, " "))) a[n++] = atol(tok);

  char c = toupper(op[0]);

  // Commands that do not address a digital output pin
  switch (c) {
    
    case 'R': 
      // Reset all pins and watches
      resetAll();
      return true;
    
    case 'V': 
      // Set verbose mode
      if (n < 1) return false;
      verbose = a[0] != 0;
      return true;
    
    case 'A': 
    // Configure an analog watch
    {
      int8_t ai = (n < 3) ? -1 : analogIndex(a[0]);
      if (ai < 0) return false;
      Watch& w = watches[ai];
      w = Watch();
      w.enabled = a[1] > 0;
      w.threshold = a[1];
      w.below = a[2] != 0;
      pinMode(a[0], INPUT);
      return true;
    }
  }

  if (n < 1 || !validOut(a[0])) return false;
  uint8_t p = a[0];

  // Commands that address a digital output pin
  switch (c) {
    
    case 'L':
      // Set pin active polarity
      if (n < 2) return false;
      stopPin(p);
      outs[p].active_low = a[1] != 0;
      claim(p);
      digitalWrite(p, inactiveLevel(p));
      return true;
  
    case 'D': 
      // Set default timeout for pin
      if (n < 2) return false;
      outs[p].default_timeout = a[1] > 0 ? a[1] : 0;
      return true;
    
    case 'W': 
      // Write digital value to pin
      if (n < 2) return false;
      stopPin(p);
      claim(p);
      digitalWrite(p, a[1] ? activeLevel(p) : inactiveLevel(p));
      if (a[1]) arm(p, n > 2 ? a[2] : 0);
      return true;
    
    case 'P': 
      // Write PWM value to pin
      if (n < 2 || !digitalPinHasPWM(p)) return false;
      stopPin(p);
      claim(p);
      analogWrite(p, constrain(a[1], 0, 255));
      if (a[1] > 0) arm(p, n > 2 ? a[2] : 0);
      return true;
    
    case 'T': 
      // Start tone on pin
      if (n < 2 || a[1] <= 0) return false;
      stopPin(p);
      claim(p);
      tone(p, a[1]);
      outs[p].toning = true;
      arm(p, n > 2 ? a[2] : 0);
      return true;
    
    case 'N': 
      // Start noise on pin
      if (n < 3 || a[1] <= 0 || a[2] <= a[1]) return false;
      stopPin(p);
      claim(p);
      noise_lo = a[1];
      noise_hi = a[2];
      noise_pin = p;
      outs[p].toning = true;
      arm(p, n > 3 ? a[3] : 0);
      return true;
    
    case 'Q': 
      // Stop pin
      stopPin(p);
      return true;
  }
  return false;
}

// ____________________________________________________________________
// Loop tasks
// ____________________________________________________________________

// Collects bytes into buf until it sees \r or \n.

void pollSerial() {
  while (Serial.available() > 0) {
    char ch = Serial.read();

    // Execute command on newline or carriage return
    if (ch == '\r' || ch == '\n') {
      if (buf_len > 0) {
        buf[buf_len] = '\0'; // Null-terminate string
        buf_len = 0;

        // Handle the command in buf
        if (!handle(buf)) Serial.println(F("ERR"));
        else if (verbose) Serial.println(F("OK"));
      }

    } else if (buf_len < BUF_LEN - 1) {
      buf[buf_len++] = ch;
    } else {
      buf_len = 0;                 // line too long: drop it
    }
  }
}


// It polls the analog sensors and reports events when thresholds are crossed.

void pollSensors() {
  unsigned long now = millis();
  for (uint8_t i = 0; i < N_ANALOG; i++) {
    Watch& w = watches[i];
    if (!w.enabled) continue;

    // analogRead() takes the analog index as well as the pin number, which
    // also works where the analog pins are not consecutive
    int v = analogRead(i);
    bool active = w.below ? (v < w.threshold) : (v > w.threshold);

    if (active && !w.active && now - w.last_active > EVENT_INTERVAL_MS) {
      w.active = true;
      w.last_active = now;
      Serial.print(F("E "));
      Serial.print(analogInputToDigitalPin(i));
      Serial.println(F(" 1"));
    } else if (!active && w.active) {
      w.active = false;
      Serial.print(F("E "));
      Serial.print(analogInputToDigitalPin(i));
      Serial.println(F(" 0"));
    }
  }
}


// It polls the timers for each pin and handles noise generation.

void pollTimers() {
  unsigned long now = millis();
  for (uint8_t p = FIRST_PIN; p <= LAST_PIN; p++) {
    if (outs[p].timed && now - outs[p].started >= outs[p].duration) stopPin(p);
  }
  if (noise_pin >= 0 && now - last_noise >= NOISE_STEP_MS) {
    last_noise = now;
    tone(noise_pin, random(noise_lo, noise_hi));
  }
}

// ____________________________________________________________________
// Setup and loop
// ____________________________________________________________________

void setup() {
  Serial.begin(BAUD);
  Serial.println(F("READY"));
}

void loop() {
  pollSerial();
  pollSensors();
  pollTimers();
}
