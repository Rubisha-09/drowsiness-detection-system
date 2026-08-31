#include <WiFi.h>
#include <WebServer.h>
#include <Wire.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>


// ============================================================
// WIFI SETTINGS
// ============================================================

const char* ssid = "esp32";
const char* password = "12345678";


// ============================================================
// OLED SETTINGS
// ============================================================

#define SCREEN_WIDTH 128
#define SCREEN_HEIGHT 64

#define OLED_RESET -1

#define OLED_ADDRESS 0x3C


Adafruit_SSD1306 display(
  SCREEN_WIDTH,
  SCREEN_HEIGHT,
  &Wire,
  OLED_RESET
);


// ============================================================
// PIN DEFINITIONS
// ============================================================

#define RED_LED_PIN 25

#define BUZZER_PIN 26


// ============================================================
// WEB SERVER
// ============================================================

WebServer server(80);


// ============================================================
// CURRENT STATUS
// ============================================================

String currentStatus = "NORMAL";

// ============================================================
// ALERT OUTPUT CONTROL
// ============================================================

bool alertActive = false;

unsigned long alertStartTime = 0;

const unsigned long ALERT_DURATION = 2000;
// ============================================================
// DISPLAY TEXT CENTERING FUNCTION
// ============================================================

void displayCenteredText(
  String text,
  int y,
  int textSize
)
{
  display.setTextSize(textSize);

  display.setTextColor(
    SSD1306_WHITE
  );

  int16_t x1;
  int16_t y1;

  uint16_t w;
  uint16_t h;


  display.getTextBounds(
    text,
    0,
    y,
    &x1,
    &y1,
    &w,
    &h
  );


  int x =
    (SCREEN_WIDTH - w) / 2;


  display.setCursor(
    x,
    y
  );


  display.println(
    text
  );
}
void startAlertOutput()
{
    alertActive = true;

    alertStartTime = millis();

    digitalWrite(
        RED_LED_PIN,
        HIGH
    );

    digitalWrite(
        BUZZER_PIN,
        HIGH
    );
}
void updateAlertOutput()
{
    if (!alertActive)
    {
        return;
    }


    if (
        millis() - alertStartTime
        >= ALERT_DURATION
    )
    {
        alertActive = false;


        digitalWrite(
            RED_LED_PIN,
            LOW
        );


        digitalWrite(
            BUZZER_PIN,
            LOW
        );
    }
}

// ============================================================
// SHOW WIFI CONNECTING
// ============================================================

void showWiFiConnecting()
{
  display.clearDisplay();

  display.setTextColor(
    SSD1306_WHITE
  );


  displayCenteredText(
    "DRIVER",
    0,
    2
  );


  displayCenteredText(
    "DROWSINESS",
    18,
    1
  );


  displayCenteredText(
    "SYSTEM",
    30,
    1
  );


  displayCenteredText(
    "Connecting WiFi...",
    48,
    1
  );


  display.display();
}


// ============================================================
// SHOW WIFI FAILED
// ============================================================

void showWiFiFailed()
{
  display.clearDisplay();


  displayCenteredText(
    "WIFI ERROR",
    0,
    2
  );


  displayCenteredText(
    "Check WiFi",
    28,
    1
  );


  displayCenteredText(
    "Restart ESP32",
    45,
    1
  );


  display.display();
}


// ============================================================
// SHOW IP ADDRESS
// ============================================================

void showIPAddress()
{
  IPAddress ip =
    WiFi.localIP();


  String ipString =
    ip.toString();


  display.clearDisplay();


  displayCenteredText(
    "WIFI CONNECTED",
    0,
    1
  );


  display.drawLine(
    0,
    12,
    127,
    12,
    SSD1306_WHITE
  );


  displayCenteredText(
    "ESP32 IP",
    18,
    1
  );


  displayCenteredText(
    ipString,
    30,
    1
  );


  displayCenteredText(
    "Enter IP in Python",
    47,
    1
  );


  display.display();
}


// ============================================================
// SHOW NORMAL STATUS
// ============================================================

void showNormal()
{
  digitalWrite(
    RED_LED_PIN,
    LOW
  );


  digitalWrite(
    BUZZER_PIN,
    LOW
  );


  display.clearDisplay();


  display.setTextColor(
    SSD1306_WHITE
  );


  displayCenteredText(
    "DRIVER STATUS",
    0,
    1
  );


  display.drawLine(
    0,
    12,
    127,
    12,
    SSD1306_WHITE
  );


  displayCenteredText(
    "NORMAL",
    22,
    2
  );


  displayCenteredText(
    "DRIVE SAFE",
    48,
    1
  );


  display.display();
}


// ============================================================
// SHOW SLEEPY ALERT
// ============================================================

void showSleepy()
{
    display.clearDisplay();

    display.setTextColor(
        SSD1306_WHITE
    );


    displayCenteredText(
        "!!! ALERT !!!",
        0,
        1
    );


    display.drawLine(
        0,
        12,
        127,
        12,
        SSD1306_WHITE
    );


    displayCenteredText(
        "SLEEPY",
        22,
        2
    );


    displayCenteredText(
        "WAKE UP!",
        48,
        1
    );


    display.display();


    // Start LED + buzzer
    startAlertOutput();
}


// ============================================================
// SHOW YAWNING ALERT
// ============================================================

void showYawning()
{
    display.clearDisplay();

    display.setTextColor(
        SSD1306_WHITE
    );


    displayCenteredText(
        "!!! WARNING !!!",
        0,
        1
    );


    display.drawLine(
        0,
        12,
        127,
        12,
        SSD1306_WHITE
    );


    displayCenteredText(
        "YAWNING",
        22,
        2
    );


    displayCenteredText(
        "TAKE CARE!",
        48,
        1
    );


    display.display();


    // Start LED + buzzer
    startAlertOutput();
}


// ============================================================
// ESP32 ALERT WEB REQUEST
// ============================================================

void handleAlert()
{
  // ----------------------------------------------------------
  // Check status parameter
  // ----------------------------------------------------------

  if (!server.hasArg("status"))
  {
    server.send(
      400,
      "text/plain",
      "Missing status parameter"
    );

    return;
  }


  // ----------------------------------------------------------
  // Read status
  // ----------------------------------------------------------

  String status =
    server.arg("status");


  status.toUpperCase();


  // ----------------------------------------------------------
  // SLEEPY
  // ----------------------------------------------------------

  if (status == "SLEEPY")
  {
    currentStatus =
      "SLEEPY";

    showSleepy();


    server.send(
      200,
      "text/plain",
      "SLEEPY ALERT"
    );

    return;
  }


  // ----------------------------------------------------------
  // YAWNING
  // ----------------------------------------------------------

  if (status == "YAWNING")
  {
    currentStatus =
      "YAWNING";

    showYawning();


    server.send(
      200,
      "text/plain",
      "YAWNING ALERT"
    );

    return;
  }


  // ----------------------------------------------------------
  // NORMAL
  // ----------------------------------------------------------

  if (status == "NORMAL")
  {
    currentStatus =
      "NORMAL";

    showNormal();


    server.send(
      200,
      "text/plain",
      "NORMAL"
    );

    return;
  }
  else if (status == "RED_EYE")
{
    currentStatus = "RED_EYE";

    showRedEye();

    server.send(
        200,
        "text/plain",
        "RED EYE ALERT"
    );

    return;
}


  // ----------------------------------------------------------
  // UNKNOWN STATUS
  // ----------------------------------------------------------

  server.send(
    400,
    "text/plain",
    "Unknown status"
  );
}


// ============================================================
// ESP32 HOME PAGE
// ============================================================

void handleRoot()
{
  String html = "";

  html += "<!DOCTYPE html>";

  html += "<html>";

  html += "<head>";

  html += "<meta name='viewport' ";
  html += "content='width=device-width,initial-scale=1'>";

  html += "<title>Driver Drowsiness ESP32</title>";

  html += "</head>";

  html += "<body>";

  html += "<h1>Driver Drowsiness Alert System</h1>";

  html += "<h2>Status: ";

  html += currentStatus;

  html += "</h2>";

  html += "<p>ESP32 is connected.</p>";

  html += "</body>";

  html += "</html>";


  server.send(
    200,
    "text/html",
    html
  );
}


// ============================================================
// STATUS API
// ============================================================

void handleStatus()
{
  String json = "";

  json += "{";

  json += "\"status\":\"";

  json += currentStatus;

  json += "\",";

  json += "\"ip\":\"";

  json += WiFi.localIP().toString();

  json += "\"";

  json += "}";


  server.send(
    200,
    "application/json",
    json
  );
}
void showRedEye()
{
    display.clearDisplay();

    display.setTextColor(
        SSD1306_WHITE
    );


    displayCenteredText(
        "!!! ALERT !!!",
        0,
        1
    );


    display.drawLine(
        0,
        12,
        127,
        12,
        SSD1306_WHITE
    );


    displayCenteredText(
        "RED EYE",
        22,
        2
    );


    displayCenteredText(
        "CHECK EYES",
        48,
        1
    );


    display.display();


    // Start LED + buzzer
    startAlertOutput();
}


// ============================================================
// SETUP
// ============================================================

void setup()
{
  // ----------------------------------------------------------
  // Serial - only for debugging
  // ----------------------------------------------------------

  Serial.begin(115200);


  // ----------------------------------------------------------
  // GPIO
  // ----------------------------------------------------------

  pinMode(
    RED_LED_PIN,
    OUTPUT
  );


  pinMode(
    BUZZER_PIN,
    OUTPUT
  );


  digitalWrite(
    RED_LED_PIN,
    LOW
  );


  digitalWrite(
    BUZZER_PIN,
    LOW
  );


  // ----------------------------------------------------------
  // OLED I2C
  // ----------------------------------------------------------

  Wire.begin(
    21,
    22
  );


  // ----------------------------------------------------------
  // OLED INITIALIZATION
  // ----------------------------------------------------------

  if (
    !display.begin(
      SSD1306_SWITCHCAPVCC,
      OLED_ADDRESS
    )
  )
  {
    Serial.println(
      "SSD1306 OLED initialization failed!"
    );


    while (true)
    {
      delay(1000);
    }
  }


  // ----------------------------------------------------------
  // Initial OLED screen
  // ----------------------------------------------------------

  display.clearDisplay();


  displayCenteredText(
    "DRIVER",
    0,
    2
  );


  displayCenteredText(
    "DROWSINESS",
    20,
    1
  );


  displayCenteredText(
    "ALERT SYSTEM",
    35,
    1
  );


  display.display();


  delay(1500);


  // ----------------------------------------------------------
  // WIFI CONNECTING
  // ----------------------------------------------------------

  WiFi.mode(
    WIFI_STA
  );


  WiFi.begin(
    ssid,
    password
  );


  showWiFiConnecting();


  Serial.println();

  Serial.println(
    "Connecting to WiFi..."
  );


  // ----------------------------------------------------------
  // Wait for WiFi
  // ----------------------------------------------------------

  int attempt = 0;


  while (
    WiFi.status()
    !=
    WL_CONNECTED
  )
  {
    delay(500);


    attempt++;


    // ----------------------------------------------
    // Small animation on OLED
    // ----------------------------------------------

    display.fillRect(
      0,
      58,
      128,
      6,
      SSD1306_BLACK
    );


    display.setCursor(
      0,
      50
    );


    display.setTextSize(1);

    display.setTextColor(
      SSD1306_WHITE
    );


    display.print(
      "Connecting"
    );


    for (
      int i = 0;
      i < (attempt % 4);
      i++
    )
    {
      display.print(".");
    }


    display.display();


    // ----------------------------------------------
    // Timeout after approximately 20 seconds
    // ----------------------------------------------

    if (attempt >= 40)
    {
      Serial.println(
        "WiFi connection failed!"
      );


      showWiFiFailed();


      delay(3000);


      ESP.restart();
    }
  }


  // ----------------------------------------------------------
  // WIFI CONNECTED
  // ----------------------------------------------------------

  Serial.println();

  Serial.println(
    "WiFi connected!"
  );


  Serial.print(
    "IP address: "
  );


  Serial.println(
    WiFi.localIP()
  );


  // ----------------------------------------------------------
  // SHOW IP ON OLED
  // ----------------------------------------------------------

  showIPAddress();


  // ----------------------------------------------------------
  // Keep IP on display for 5 seconds
  // ----------------------------------------------------------

  delay(5000);


  // ----------------------------------------------------------
  // Start normal driver status screen
  // ----------------------------------------------------------

  showNormal();


  // ----------------------------------------------------------
  // WEB SERVER ROUTES
  // ----------------------------------------------------------

  server.on(
    "/",
    handleRoot
  );


  server.on(
    "/alert",
    handleAlert
  );


  server.on(
    "/status",
    handleStatus
  );


  // ----------------------------------------------------------
  // START WEB SERVER
  // ----------------------------------------------------------

  server.begin();


  Serial.println(
    "Web server started!"
  );
}


// ============================================================
// LOOP
// ============================================================

void loop()
{
  // Handle incoming HTTP requests

  server.handleClient();
  updateAlertOutput();


  // ----------------------------------------------------------
  // Check WiFi connection
  // ----------------------------------------------------------

  if (
    WiFi.status()
    !=
    WL_CONNECTED
  )
  {
    // Try reconnecting

    WiFi.reconnect();
  }
}
