from flask import (
    Flask,
    redirect,
    render_template,
    Response,
    jsonify,
    session,
    url_for,
    request,
    flash
)

import cv2
import dlib
import time
import pyttsx3
import winsound
import os
import requests
import threading
import queue
from tensorflow.keras.models import load_model
from PIL import Image
import numpy as np
from werkzeug.utils import secure_filename
from datetime import datetime

from sqlalchemy import (
    create_engine,
    Column,
    Integer,
    String,
    DateTime
)

from sqlalchemy.ext.declarative import declarative_base
from sqlalchemy.orm import sessionmaker

from sqlalchemy.exc import IntegrityError

from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from flask_socketio import SocketIO

from imutils import face_utils

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)


# ============================================================
# FLASK APPLICATION
# ============================================================

app = Flask(__name__)

app.config['SECRET_KEY'] = '@#$%^&*()'

socketio = SocketIO(
    app,
    async_mode='threading'
)


# ============================================================
# DATABASE CONFIGURATION
# ============================================================

basedir = os.path.abspath(
    os.path.dirname(__file__)
)

db_path = os.path.join(
    basedir,
    'your_database.db'
)


app.config[
    'SQLALCHEMY_DATABASE_URI'
] = 'sqlite:///' + db_path

app.config[
    'SQLALCHEMY_TRACK_MODIFICATIONS'
] = False


db = SQLAlchemy(app)

migrate = Migrate(
    app,
    db
)


# ============================================================
# ORIGINAL SQLALCHEMY DATABASE
# ============================================================

engine = create_engine(
    'sqlite:///' + db_path,
    echo=False,
    connect_args={
        "check_same_thread": False
    }
)

Base = declarative_base()


class DetectionEvent(Base):

    __tablename__ = 'detection_events'

    id = Column(
        Integer,
        primary_key=True
    )

    timestamp = Column(
        DateTime,
        default=datetime.now
    )

    event_type = Column(
        String
    )


Base.metadata.create_all(
    engine
)


Session = sessionmaker(
    bind=engine
)


# ============================================================
# USER AUTHENTICATION
# ============================================================

class User(db.Model):

    id = db.Column(
        db.Integer,
        primary_key=True
    )

    name = db.Column(
        db.String(100),
        nullable=False
    )

    email = db.Column(
        db.String(100),
        unique=True,
        nullable=False
    )

    password_hash = db.Column(
        db.String(255),
        nullable=False
    )


# ============================================================
# ESP32 CONFIGURATION
# ============================================================

# ------------------------------------------------------------
# CHANGE THIS IP TO THE IP SHOWN ON YOUR ESP32 OLED
# Example:
#
# ESP32_IP = "192.168.1.107"
# ------------------------------------------------------------

ESP32_IP = "10.221.39.251"

ESP32_URL = (
    f"http://{ESP32_IP}/alert"
)
# ============================================================
# EYE REDNESS DETECTION CONFIGURATION
# ============================================================

EYE_REDNESS_MODEL_PATH = os.path.join(
    basedir,
    "model.h5"
)

EYE_UPLOAD_FOLDER = os.path.join(
    basedir,
    "static",
    "eye_uploads"
)

os.makedirs(
    EYE_UPLOAD_FOLDER,
    exist_ok=True
)


# Load eye redness model ONCE
try:

    eye_redness_model = load_model(
        EYE_REDNESS_MODEL_PATH,
        compile=False
    )

    print(
        "[EYE MODEL] Eye redness model loaded successfully"
    )

except Exception as e:

    eye_redness_model = None

    print(
        f"[EYE MODEL] Model loading failed: {e}"
    )

# ============================================================
# QUEUES
# ============================================================

# ESP32 communication queue
esp32_queue = queue.Queue(
    maxsize=10
)


# Voice queue
voice_queue = queue.Queue(
    maxsize=10
)


# Audio queue
audio_queue = queue.Queue(
    maxsize=10
)


# ============================================================
# ESP32 STATE
# ============================================================

current_esp32_status = "NORMAL"

esp32_status_lock = threading.Lock()

last_sent_esp32_alert = "NORMAL"
# ============================================================
# ALERT STATE
# ============================================================

current_alert = "NORMAL"

alert_state_lock = threading.Lock()


# ============================================================
# PREVENT REPEATED EVENTS
# ============================================================

last_database_event = None

last_database_event_time = 0

DATABASE_EVENT_COOLDOWN = 5.0


# ============================================================
# VOICE COOLDOWN
# ============================================================

last_voice_message = ""

last_voice_time = 0

VOICE_COOLDOWN = 5.0


# ============================================================
# AUDIO COOLDOWN
# ============================================================

last_audio_alert = ""

last_audio_time = 0

AUDIO_COOLDOWN = 1.0


# ============================================================
# DROWSINESS THRESHOLDS
# ============================================================

EAR_THRESHOLD = 0.25

YAWN_VERTICAL_THRESHOLD = 30

YAWN_CONSECUTIVE_FRAMES_THRESHOLD = 15

EYES_CLOSED_DURATION_THRESHOLD = 3.0

EYES_OPEN_DURATION_THRESHOLD = 15.0


# ============================================================
# DLIB INITIALIZATION
# ============================================================

detector = dlib.get_frontal_face_detector()

predictor = dlib.shape_predictor(
    "shape_predictor_68_face_landmarks.dat"
)


# ============================================================
# GLOBAL DETECTION VARIABLES
# ============================================================

blink_counter = 0

yawn_counter = 0

eyes_closed_timer_start = None

eyes_open_timer_start = None


# ============================================================
# CAMERA STATE
# ============================================================

camera = None

camera_lock = threading.Lock()


# ============================================================
# HELPER: NON-BLOCKING QUEUE PUT
# ============================================================

def safe_queue_put(
    target_queue,
    item
):

    try:

        # If queue is full, remove oldest item
        if target_queue.full():

            try:

                target_queue.get_nowait()

            except queue.Empty:

                pass


        target_queue.put_nowait(
            item
        )

        return True

    except queue.Full:

        return False


# ============================================================
# ESP32 ALERT FUNCTION
# ============================================================

def send_alert_to_esp32(
    alert_type
):

    global current_esp32_status

    alert_type = alert_type.upper()


    # with esp32_status_lock:

    #     # ----------------------------------------------------
    #     # Prevent duplicate commands
    #     # ----------------------------------------------------

    #     if (
    #         current_esp32_status
    #         ==
    #         alert_type
    #     ):

    #         return


    #     current_esp32_status = (
    #         alert_type
    #     )


    # --------------------------------------------------------
    # Put command into background queue
    # --------------------------------------------------------

    safe_queue_put(
        esp32_queue,
        alert_type
    )

def change_esp32_state(new_state):

    global last_sent_esp32_alert

    new_state = new_state.upper()

    # Only send when state changes
    if new_state == last_sent_esp32_alert:
        return

    print(
        f"[ESP32] State change: "
        f"{last_sent_esp32_alert} -> {new_state}"
    )

    last_sent_esp32_alert = new_state

    safe_queue_put(
        esp32_queue,
        new_state
    )
# ============================================================
# EYE REDNESS ESP32 ALERT
# ============================================================

def send_eye_redness_alert(result):

    result = result.upper()

    if result == "RED_EYE":

        print("[ESP32] Eye redness detected")

        # Send to ESP32
        safe_queue_put(
            esp32_queue,
            "RED_EYE"
        )

        # Voice alert
        queue_voice_message(
            "Alert. Red eye detected. Please check your eyes."
        )

    elif result == "NORMAL_EYE":

        print("[ESP32] Normal eye detected")

        # Send normal status to ESP32
        safe_queue_put(
            esp32_queue,
            "NORMAL"
        )
# ============================================================
# EYE REDNESS PREDICTION
# ============================================================

def predict_eye_redness(image_path):

    if eye_redness_model is None:

        return {
            "success": False,
            "message": "Eye redness model is not loaded."
        }


    try:

        # ----------------------------------------------------
        # Open image
        # ----------------------------------------------------

        image = Image.open(
            image_path
        ).convert("RGB")


        # ----------------------------------------------------
        # Resize exactly as your original model code
        # ----------------------------------------------------

        image = image.resize(
            (128, 128)
        )


        # ----------------------------------------------------
        # Convert to NumPy
        # ----------------------------------------------------

        image_array = np.array(
            image,
            dtype=np.float32
        )


        # ----------------------------------------------------
        # Normalize
        # ----------------------------------------------------

        image_array = (
            image_array / 255.0
        )


        # ----------------------------------------------------
        # Add batch dimension
        # ----------------------------------------------------

        image_array = np.expand_dims(
            image_array,
            axis=0
        )


        # ----------------------------------------------------
        # Prediction
        # ----------------------------------------------------

        predictions = eye_redness_model.predict(
            image_array,
            verbose=0
        )


        # ----------------------------------------------------
        # Get predicted class
        # ----------------------------------------------------

        predicted_class = int(
            np.argmax(
                predictions[0]
            )
        )


        # ----------------------------------------------------
        # Confidence
        # ----------------------------------------------------

        confidence = float(
            np.max(
                predictions[0]
            ) * 100
        )


        # ----------------------------------------------------
        # Class mapping from your original code
        # ----------------------------------------------------

        if predicted_class == 0:

            result = "Normal_Eye"

        else:

            result = "Red_Eye"


        return {

            "success": True,

            "result": result,

            "class": predicted_class,

            "confidence": confidence

        }


    except Exception as e:

        print(
            f"[EYE MODEL] Prediction error: {e}"
        )


        return {

            "success": False,

            "message": str(e)

        }
# ============================================================
# ESP32 COMMUNICATION THREAD
# ============================================================

def esp32_worker():

    print(
        "[ESP32] Communication thread started"
    )


    while True:

        try:

            alert_type = (
                esp32_queue.get()
            )


            try:

                response = requests.get(

                    ESP32_URL,

                    params={
                        "status":
                            alert_type
                    },

                    timeout=0.5
                )


                if response.status_code == 200:

                    print(
                        f"[ESP32] Sent: "
                        f"{alert_type}"
                    )

                else:

                    print(
                        f"[ESP32] HTTP error: "
                        f"{response.status_code}"
                    )


            except (
                requests.exceptions.RequestException
            ) as e:

                # ------------------------------------------------
                # VERY IMPORTANT:
                #
                # ESP32 failure does NOT affect OpenCV.
                # ------------------------------------------------

                print(
                    f"[ESP32] Connection failed: {e}"
                )


            finally:

                esp32_queue.task_done()


        except Exception as e:

            print(
                f"[ESP32] Worker error: {e}"
            )

            time.sleep(
                0.1
            )


# ============================================================
# VOICE ALERT FUNCTION
# ============================================================

def queue_voice_message(
    message
):

    global last_voice_message
    global last_voice_time

    current_time = time.time()


    # --------------------------------------------------------
    # Prevent repeated voice
    # --------------------------------------------------------

    if (
        message
        ==
        last_voice_message
        and
        current_time
        -
        last_voice_time
        <
        VOICE_COOLDOWN
    ):

        return


    last_voice_message = message

    last_voice_time = current_time


    safe_queue_put(
        voice_queue,
        message
    )


# ============================================================
# VOICE THREAD
# ============================================================

def voice_worker():

    print(
        "[VOICE] Background voice thread started"
    )


    # --------------------------------------------------------
    # Create pyttsx3 ONLY in this thread
    # --------------------------------------------------------

    try:

        engine = pyttsx3.init()

        engine.setProperty(
            'rate',
            165
        )

        engine.setProperty(
            'volume',
            1.0
        )


    except Exception as e:

        print(
            f"[VOICE] Initialization error: {e}"
        )

        engine = None


    while True:

        try:

            message = (
                voice_queue.get()
            )


            if engine is not None:

                try:

                    engine.say(
                        message
                    )

                    engine.runAndWait()


                except Exception as e:

                    print(
                        f"[VOICE] Error: {e}"
                    )


            voice_queue.task_done()


        except Exception as e:

            print(
                f"[VOICE] Worker error: {e}"
            )

            time.sleep(
                0.1
            )


# ============================================================
# AUDIO ALERT FUNCTION
# ============================================================

def queue_audio_alert(
    alert_name
):

    global last_audio_alert
    global last_audio_time

    current_time = time.time()


    if (
        alert_name
        ==
        last_audio_alert
        and
        current_time
        -
        last_audio_time
        <
        AUDIO_COOLDOWN
    ):

        return


    last_audio_alert = alert_name

    last_audio_time = current_time


    safe_queue_put(
        audio_queue,
        alert_name
    )


# ============================================================
# AUDIO THREAD
# ============================================================

def audio_worker():

    print(
        "[AUDIO] Background audio thread started"
    )


    while True:

        try:

            alert_name = (
                audio_queue.get()
            )


            try:

                # --------------------------------------------
                # Windows Beep
                # --------------------------------------------

                if alert_name == "SLEEPY":

                    winsound.Beep(
                        1000,
                        500
                    )


                elif alert_name == "YAWNING":

                    winsound.Beep(
                        1200,
                        250
                    )


                elif alert_name == "NORMAL":

                    pass


            except Exception as e:

                print(
                    f"[AUDIO] Error: {e}"
                )


            audio_queue.task_done()


        except Exception as e:

            print(
                f"[AUDIO] Worker error: {e}"
            )

            time.sleep(
                0.1
            )


# ============================================================
# START BACKGROUND THREADS
# ============================================================

esp32_thread = threading.Thread(

    target=esp32_worker,

    daemon=True,

    name="ESP32-Worker"
)

esp32_thread.start()


voice_thread = threading.Thread(

    target=voice_worker,

    daemon=True,

    name="Voice-Worker"
)

voice_thread.start()


audio_thread = threading.Thread(

    target=audio_worker,

    daemon=True,

    name="Audio-Worker"
)

audio_thread.start()


# ============================================================
# EYE ASPECT RATIO
# ============================================================

def eye_aspect_ratio(
    eye
):

    A = cv2.norm(
        eye[1] - eye[5]
    )

    B = cv2.norm(
        eye[2] - eye[4]
    )

    C = cv2.norm(
        eye[0] - eye[3]
    )


    if C == 0:

        return 0


    ear = (
        A + B
    ) / (
        2.0 * C
    )


    return ear


# ============================================================
# SAVE DATABASE EVENT
# ============================================================

def save_detection_event(
    session,
    event_type
):

    global last_database_event
    global last_database_event_time

    current_time = time.time()


    # --------------------------------------------------------
    # Prevent duplicate database entries
    # --------------------------------------------------------

    if (
        event_type
        ==
        last_database_event
        and
        current_time
        -
        last_database_event_time
        <
        DATABASE_EVENT_COOLDOWN
    ):

        return


    try:

        event = DetectionEvent(

            event_type=event_type

        )


        session.add(
            event
        )

        session.commit()


        last_database_event = (
            event_type
        )

        last_database_event_time = (
            current_time
        )


        print(
            f"[DATABASE] "
            f"Saved: {event_type}"
        )


    except Exception as e:

        session.rollback()


        print(
            f"[DATABASE] "
            f"Error: {e}"
        )


# ============================================================
# SET ALERT STATE
# ============================================================

def set_alert_state(new_state):

    global current_alert

    new_state = new_state.upper()

    with alert_state_lock:

        if current_alert == new_state:
            return

        current_alert = new_state

    print(
        f"[ALERT] State changed to: {new_state}"
    )

    # ========================================================
    # SLEEPY
    # ========================================================

    if new_state == "SLEEPY":

        change_esp32_state(
            "SLEEPY"
        )

        queue_audio_alert(
            "SLEEPY"
        )

        queue_voice_message(
            "Alert. You feel sleepy. Please wake up."
        )


    # ========================================================
    # YAWNING
    # ========================================================

    elif new_state == "YAWNING":

        change_esp32_state(
            "YAWNING"
        )

        queue_audio_alert(
            "YAWNING"
        )

        queue_voice_message(
            "Alert. Yawning detected."
        )


    # ========================================================
    # NORMAL
    # ========================================================

    elif new_state == "NORMAL":

        change_esp32_state(
            "NORMAL"
        )


# ============================================================
# GET CURRENT ALERT
# ============================================================

def get_current_alert():

    with alert_state_lock:

        return current_alert


# ============================================================
# DROWSINESS DETECTION
# ============================================================

def detect_drowsiness(
    frame,
    session
):

    global blink_counter
    global yawn_counter

    global eyes_closed_timer_start
    global eyes_open_timer_start


    # ========================================================
    # GRAYSCALE
    # ========================================================

    gray = cv2.cvtColor(
        frame,
        cv2.COLOR_BGR2GRAY
    )


    # ========================================================
    # FACE DETECTION
    # ========================================================

    faces = detector(
        gray
    )


    # --------------------------------------------------------
    # NO FACE
    # --------------------------------------------------------

    if len(faces) == 0:

        cv2.putText(

            frame,

            "NO FACE DETECTED",

            (50, 50),

            cv2.FONT_HERSHEY_SIMPLEX,

            0.8,

            (0, 255, 255),

            2
        )


        return frame


    # ========================================================
    # PROCESS FIRST FACE
    # ========================================================

    face = faces[0]


    landmarks = face_utils.shape_to_np(

        predictor(
            gray,
            face
        )

    )


    # ========================================================
    # MOUTH
    # ========================================================

    mouth_top = (
        landmarks[51][1]
    )

    mouth_bottom = (
        landmarks[57][1]
    )


    yawn_vertical_distance = (

        mouth_bottom
        -
        mouth_top

    )


    # ========================================================
    # EYES
    # ========================================================

    eye_left = landmarks[42:48]

    eye_right = landmarks[36:42]


    left_ear = eye_aspect_ratio(
        eye_left
    )

    right_ear = eye_aspect_ratio(
        eye_right
    )


    average_ear = (

        left_ear
        +
        right_ear

    ) / 2.0


    # ========================================================
    # DISPLAY EAR
    # ========================================================

    cv2.putText(

        frame,

        f"EAR: {average_ear:.2f}",

        (50, 200),

        cv2.FONT_HERSHEY_SIMPLEX,

        0.7,

        (255, 255, 0),

        2
    )


    # ========================================================
    # CLOSED EYES
    # ========================================================

    if average_ear < EAR_THRESHOLD:

        blink_counter += 1


        if eyes_closed_timer_start is None:

            eyes_closed_timer_start = (
                time.time()
            )


            eyes_open_timer_start = None


    else:

        blink_counter = 0

        eyes_closed_timer_start = None


    # ========================================================
    # OPEN EYES TIMER
    # ========================================================

    if average_ear >= EAR_THRESHOLD:

        if eyes_open_timer_start is None:

            eyes_open_timer_start = (
                time.time()
            )


    # ========================================================
    # SLEEPY DETECTION
    # ========================================================

    sleepy_detected = False


    if eyes_closed_timer_start is not None:

        closed_duration = (

            time.time()
            -
            eyes_closed_timer_start

        )


        if (
            closed_duration
            >=
            EYES_CLOSED_DURATION_THRESHOLD
        ):

            sleepy_detected = True


            cv2.putText(

                frame,

                "SLEEPY - WAKE UP!",

                (50, 100),

                cv2.FONT_HERSHEY_SIMPLEX,

                1,

                (0, 0, 255),

                2,

                cv2.LINE_AA
            )


            save_detection_event(

                session,

                "Eyes Closed (sleepy)"

            )


    # ========================================================
    # EYES OPEN TOO LONG
    # ========================================================

    eyes_open_too_long = False


    if eyes_open_timer_start is not None:

        open_duration = (

            time.time()
            -
            eyes_open_timer_start

        )


        if (
            open_duration
            >=
            EYES_OPEN_DURATION_THRESHOLD
        ):

            eyes_open_too_long = True


            cv2.putText(

                frame,

                "Eyes Open Too Long",

                (50, 150),

                cv2.FONT_HERSHEY_SIMPLEX,

                0.9,

                (0, 0, 255),

                2,

                cv2.LINE_AA
            )


    # ========================================================
    # YAWNING DETECTION
    # ========================================================

    if (
        yawn_vertical_distance
        >
        YAWN_VERTICAL_THRESHOLD
    ):

        yawn_counter += 1

    else:

        yawn_counter = 0


    yawning_detected = (

        yawn_counter
        >=
        YAWN_CONSECUTIVE_FRAMES_THRESHOLD

    )


    if yawning_detected:

        cv2.putText(

            frame,

            "YAWNING DETECTED",

            (50, 50),

            cv2.FONT_HERSHEY_SIMPLEX,

            1,

            (0, 0, 255),

            2,

            cv2.LINE_AA
        )


        save_detection_event(

            session,

            "Yawning Detected"

        )


    # ========================================================
    # ALERT PRIORITY
    # ========================================================

    # Sleepy has highest priority

    if (
        sleepy_detected
        or
        eyes_open_too_long
    ):

        set_alert_state(
            "SLEEPY"
        )


    elif yawning_detected:

        set_alert_state(
            "YAWNING"
        )


    else:

        set_alert_state(
            "NORMAL"
        )


    # ========================================================
    # DRAW FACIAL LANDMARKS
    # ========================================================

    for (
        x,
        y
    ) in landmarks:

        cv2.circle(

            frame,

            (x, y),

            2,

            (0, 255, 0),

            -1
        )


    # ========================================================
    # ALERT STATUS ON SCREEN
    # ========================================================

    alert = get_current_alert()


    if alert == "NORMAL":

        status_text = (
            "STATUS: NORMAL"
        )

        status_color = (
            0,
            255,
            0
        )


    elif alert == "YAWNING":

        status_text = (
            "STATUS: YAWNING"
        )

        status_color = (
            0,
            165,
            255
        )


    else:

        status_text = (
            "STATUS: SLEEPY"
        )

        status_color = (
            0,
            0,
            255
        )


    cv2.putText(

        frame,

        status_text,

        (50, 240),

        cv2.FONT_HERSHEY_SIMPLEX,

        0.8,

        status_color,

        2
    )


    return frame


# ============================================================
# CAMERA FRAME GENERATOR
# ============================================================

def gen_frames_and_save():

    global camera


    # --------------------------------------------------------
    # Open camera
    # --------------------------------------------------------

    camera = cv2.VideoCapture(
        0
    )


    if not camera.isOpened():

        print(
            "[CAMERA] "
            "Unable to open camera"
        )

        return


    # --------------------------------------------------------
    # Camera resolution
    # --------------------------------------------------------

    camera.set(
        cv2.CAP_PROP_FRAME_WIDTH,
        640
    )

    camera.set(
        cv2.CAP_PROP_FRAME_HEIGHT,
        480
    )


    # --------------------------------------------------------
    # Main camera loop
    # --------------------------------------------------------

    while True:

        success, frame = (
            camera.read()
        )


        if not success:

            print(
                "[CAMERA] "
                "Frame read failed"
            )

            break


        session_db = None


        try:

            # ------------------------------------------------
            # Database session
            # ------------------------------------------------

            session_db = Session()


            # ------------------------------------------------
            # Drowsiness detection
            # ------------------------------------------------

            frame = detect_drowsiness(

                frame,

                session_db

            )


        except Exception as e:

            print(
                f"[DETECTION] Error: {e}"
            )


        finally:

            if session_db is not None:

                try:

                    session_db.close()

                except:

                    pass


        # ====================================================
        # JPEG ENCODING
        # ====================================================

        ret, buffer = cv2.imencode(

            '.jpg',

            frame,

            [
                int(cv2.IMWRITE_JPEG_QUALITY),
                80
            ]

        )


        if not ret:

            continue


        frame_bytes = (
            buffer.tobytes()
        )


        # ====================================================
        # STREAM FRAME
        # ====================================================

        yield (

            b'--frame\r\n'

            b'Content-Type: image/jpeg\r\n\r\n'

            +
            frame_bytes

            +
            b'\r\n'

        )


    # --------------------------------------------------------
    # Release camera
    # --------------------------------------------------------

    try:

        camera.release()

    except:

        pass


# ============================================================
# MAIN PAGE
# ============================================================

@app.route('/')
def mainf():

    return render_template(
        'main.html'
    )


# ============================================================
# HOME
# ============================================================

@app.route('/home')
def index():

    return render_template(
        'index.html'
    )
# ============================================================
# EYE REDNESS DETECTION PAGE
# ============================================================

@app.route(
    '/eye_redness',
    methods=['GET']
)
def eye_redness():

    return render_template(
        'eye_redness.html'
    )
# ============================================================
# EYE REDNESS PREDICTION ROUTE
# ============================================================

@app.route(
    '/predict_eye_redness',
    methods=['POST']
)
def predict_eye_redness_route():

    # --------------------------------------------------------
    # Check file
    # --------------------------------------------------------

    if 'eye_image' not in request.files:

        flash(
            'Please select an eye image.',
            'danger'
        )

        return redirect(
            url_for('eye_redness')
        )


    file = request.files[
        'eye_image'
    ]


    if file.filename == '':

        flash(
            'Please select an eye image.',
            'danger'
        )

        return redirect(
            url_for('eye_redness')
        )


    # --------------------------------------------------------
    # Save image
    # --------------------------------------------------------

    filename = secure_filename(
        file.filename
    )


    # Add timestamp so files don't overwrite
    timestamp = datetime.now().strftime(
        "%Y%m%d_%H%M%S_%f"
    )


    filename = (
        timestamp
        +
        "_"
        +
        filename
    )


    image_path = os.path.join(
        EYE_UPLOAD_FOLDER,
        filename
    )


    file.save(
        image_path
    )


    # --------------------------------------------------------
    # Predict
    # --------------------------------------------------------

    prediction = predict_eye_redness(
        image_path
    )


    if not prediction["success"]:

        flash(
            prediction["message"],
            'danger'
        )

        return redirect(
            url_for('eye_redness')
        )


    result = prediction[
        "result"
    ]

    confidence = prediction[
        "confidence"
    ]


    # --------------------------------------------------------
    # Send result to ESP32
    # --------------------------------------------------------

    if result == "Red_Eye":

        send_eye_redness_alert(
            "RED_EYE"
        )

    else:

        send_eye_redness_alert(
            "NORMAL_EYE"
        )


    # --------------------------------------------------------
    # Result page
    # --------------------------------------------------------

    return render_template(

        'eye_redness.html',

        prediction=result,

        confidence=confidence,

        image_filename=filename

    )

# ============================================================
# VIDEO FEED
# ============================================================

@app.route('/video_feed')
def video_feed():

    return Response(

        gen_frames_and_save(),

        mimetype=(
            'multipart/x-mixed-replace; '
            'boundary=frame'
        )

    )


# ============================================================
# LATEST STATISTICS
# ============================================================

@app.route(
    '/latest_statistics'
)
def latest_statistics():

    session_db = Session()


    try:

        (
            yawning_events,
            sleepy_events,
            total_events
        ) = calculate_statistics(

            session_db

        )


    finally:

        session_db.close()


    return jsonify({

        'yawning_events':
            yawning_events,

        'sleepy_events':
            sleepy_events,

        'total_events':
            total_events

    })


# ============================================================
# CURRENT ESP32 STATUS
# ============================================================

@app.route(
    '/esp32_status'
)
def esp32_status():

    with esp32_status_lock:

        status = (
            current_esp32_status
        )


    with alert_state_lock:

        alert = (
            current_alert
        )


    return jsonify({

        'esp32_status':
            status,

        'alert':
            alert,

        'esp32_url':
            ESP32_URL

    })


# ============================================================
# CURRENT DRIVER STATUS
# ============================================================

@app.route(
    '/driver_status'
)
def driver_status():

    with alert_state_lock:

        status = (
            current_alert
        )


    return jsonify({

        'status':
            status

    })


# ============================================================
# SOCKETIO
# ============================================================

@socketio.on(
    'update_chart'
)
def handle_update_chart(
    yawning_events,
    sleepy_events
):

    socketio.emit(

        'update_chart',

        {

            'yawning_events':
                yawning_events,

            'sleepy_events':
                sleepy_events

        }

    )


# ============================================================
# CALCULATE STATISTICS
# ============================================================

def calculate_statistics(
    session_db
):

    yawning_events = (

        session_db
        .query(
            DetectionEvent
        )
        .filter_by(
            event_type=
            'Yawning Detected'
        )
        .count()

    )


    sleepy_events = (

        session_db
        .query(
            DetectionEvent
        )
        .filter_by(
            event_type=
            'Eyes Closed (sleepy)'
        )
        .count()

    )


    total_events = (

        session_db
        .query(
            DetectionEvent
        )
        .count()

    )


    return (

        yawning_events,

        sleepy_events,

        total_events

    )


# ============================================================
# REGISTER
# ============================================================

@app.route(
    '/register',
    methods=[
        'GET',
        'POST'
    ]
)
def register():

    if request.method == 'POST':

        Name = request.form[
            'name'
        ]

        Email = request.form[
            'email'
        ]

        password = request.form[
            'password'
        ]


        hashed_password = (

            generate_password_hash(
                password
            )

        )


        user = User(

            name=Name,

            email=Email,

            password_hash=
                hashed_password

        )


        try:

            db.session.add(
                user
            )

            db.session.commit()


            flash(

                'Registration successful! '
                'Please log in.',

                'success'

            )


            return redirect(
                url_for('login')
            )


        except IntegrityError:

            db.session.rollback()


            flash(

                'Email already exists. '
                'Please use a different email.',

                'danger'

            )


    return render_template(
        'register.html'
    )


# ============================================================
# LOGIN
# ============================================================

@app.route(
    '/login',
    methods=[
        'GET',
        'POST'
    ]
)
def login():

    if request.method == 'POST':

        email = request.form[
            'email'
        ]

        password = request.form[
            'password'
        ]


        user = (

            User.query
            .filter_by(
                email=email
            )
            .first()

        )


        if (

            user

            and

            check_password_hash(

                user.password_hash,

                password

            )

        ):

            flash(

                'Logged in successfully!',

                'success'

            )


            session[
                'user_name'
            ] = user.name


            session[
                'user_id'
            ] = user.id


            # ------------------------------------------------
            # Clear old detection events
            # ------------------------------------------------

            db_session = Session()


            try:

                all_records = (

                    db_session
                    .query(
                        DetectionEvent
                    )
                    .all()

                )


                for record in all_records:

                    db_session.delete(
                        record
                    )


                db_session.commit()


            except Exception as e:

                db_session.rollback()


                print(

                    f"[DATABASE] "
                    f"Clear error: {e}"

                )


            finally:

                db_session.close()


            return redirect(
                url_for('index')
            )


        else:

            flash(

                'Invalid email or password.',

                'danger'

            )


    return render_template(
        'login.html'
    )


# ============================================================
# CREATE DATABASE
# ============================================================

def create_db():

    with app.app_context():

        db.create_all()


# ============================================================
# APPLICATION START
# ============================================================

if __name__ == '__main__':

    create_db()


    print()
    print(
        "================================================"
    )
    print(
        " DRIVER DROWSINESS DETECTION SYSTEM"
    )
    print(
        "================================================"
    )
    print(
        f"ESP32 URL : {ESP32_URL}"
    )
    print(
        "ESP32     : Background Thread"
    )
    print(
        "VOICE     : Background Thread"
    )
    print(
        "AUDIO     : Background Thread"
    )
    print(
        "================================================"
    )
    print()


    socketio.run(

        app,

        host='0.0.0.0',

        port=5000,

        debug=True,

        allow_unsafe_werkzeug=True

    )