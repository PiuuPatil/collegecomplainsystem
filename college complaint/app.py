from flask import Flask, render_template, request, redirect, url_for, session, flash
import pickle
import sqlite3
import uuid
import re
from pathlib import Path
from datetime import datetime
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = "replace-with-a-long-random-secret"

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "college_complaints.db"
UPLOAD_FOLDER = BASE_DIR / "static" / "resolution_proofs"

UPLOAD_FOLDER.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {"png", "jpg", "jpeg", "webp"}


# =====================================
# LOAD AI MODEL
# =====================================
try:
    with open(BASE_DIR / "complaint_model.pkl", "rb") as file:
        model = pickle.load(file)
except FileNotFoundError:
    model = None
    print("Warning: complaint_model.pkl not found.")


# =====================================
# DATABASE CONNECTION
# =====================================
def get_db_connection():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


# =====================================
# INITIALIZE DATABASE
# =====================================
def init_db():
    conn = get_db_connection()

    try:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS students (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                department TEXT NOT NULL,
                password TEXT NOT NULL
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS complaints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                complaint_id TEXT UNIQUE NOT NULL,
                student_email TEXT NOT NULL,
                complaint TEXT NOT NULL,
                category TEXT,
                priority TEXT DEFAULT 'Normal',
                department TEXT,
                status TEXT DEFAULT 'Pending',
                created_at TEXT
            )
        """)

        conn.execute("""
            CREATE TABLE IF NOT EXISTS management (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL,
                email TEXT UNIQUE NOT NULL,
                department TEXT NOT NULL DEFAULT '',
                password TEXT NOT NULL
            )
        """)

        # Check management columns
        management_columns = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(management)"
            ).fetchall()
        }

        if "department" not in management_columns:
            conn.execute("""
                ALTER TABLE management
                ADD COLUMN department TEXT NOT NULL DEFAULT ''
            """)

        # Check complaint columns
        complaint_columns = {
            row["name"]
            for row in conn.execute(
                "PRAGMA table_info(complaints)"
            ).fetchall()
        }

        migrations = {
            "complaint_id": "TEXT",
            "student_email": "TEXT",
            "complaint": "TEXT",
            "category": "TEXT",
            "priority": "TEXT DEFAULT 'Normal'",
            "department": "TEXT",
            "status": "TEXT DEFAULT 'Pending'",
            "created_at": "TEXT",
            "resolution_proof": "TEXT"
        }

        for column_name, column_definition in migrations.items():
            if column_name not in complaint_columns:
                conn.execute(
                    f"ALTER TABLE complaints ADD COLUMN "
                    f"{column_name} {column_definition}"
                )

        conn.commit()

    finally:
        conn.close()


# =====================================
# DEPARTMENT NAME NORMALIZATION
# =====================================
def normalize_department(department):
    department = str(department or "").strip().lower()

    # Remove the word department
    department = re.sub(r"\bdepartment\b", "", department)

    # Remove spaces and special characters
    department = re.sub(r"[^a-z0-9]", "", department)

    return department


# =====================================
# CHECK MANAGEMENT DEPARTMENT
# =====================================
def get_management_department(conn):
    management_email = session.get("management_email")

    if not management_email:
        return None

    management = conn.execute("""
        SELECT department
        FROM management
        WHERE LOWER(email) = LOWER(?)
    """, (management_email,)).fetchone()

    if not management:
        return None

    return management["department"]


# =====================================
# CHECK DEPARTMENT OWNERSHIP
# =====================================
def department_matches(complaint_department, management_department):
    complaint_name = normalize_department(complaint_department)
    management_name = normalize_department(management_department)

    if not complaint_name or not management_name:
        return False

    return complaint_name == management_name


# =====================================
# DEPARTMENT MAPPING
# =====================================
def get_department(complaint_text, category):

    text = str(complaint_text or "").lower()
    cat = str(category or "").lower()

    if any(w in text for w in [
        "washroom", "toilet", "garbage", "dustbin",
        "dirty", "cleaning", "bad smell", "waste", "sweeping"
    ]):
        return "Housekeeping Department"

    if any(w in text for w in [
        "water leak", "water leakage", "leaking tap",
        "water tap", "water supply", "pipe leakage",
        "drainage", "no water", "plumbing"
    ]):
        return "Plumbing Department"

    if any(w in text for w in [
        "electric shock", "wiring", "short circuit",
        "power failure", "electricity", "electrical fault",
        "bulb not working", "light not working", "electric board"
    ]):
        return "Electrical Department"

    if any(w in text for w in [
        "library", "book issue", "books", "library card"
    ]):
        return "Library Department"

    if any(w in text for w in [
        "hostel", "dormitory", "room allocation", "hostel room"
    ]):
        return "Hostel Department"

    if any(w in text for w in [
        "bus", "transport", "college bus", "bus route"
    ]):
        return "Transport Department"

    if any(w in text for w in [
        "security guard", "security", "theft",
        "unauthorized entry", "lost item"
    ]):
        return "Security Department"

    if any(w in text for w in [
        "building crack", "wall crack", "building damage",
        "campus road", "road damage", "broken road", "construction"
    ]):
        return "Civil Department"

    if any(w in text for w in [
        "laboratory", "laboratory equipment", "lab equipment",
        "lab computer", "computer lab", "laboratory computer",
        "lab instruments"
    ]):
        return "Academic/Lab Department"

    if any(w in text for w in [
        "computer", "keyboard", "printer", "internet",
        "wifi", "wi-fi", "network", "software",
        "projector system", "website", "login"
    ]):
        return "IT Department"

    if any(w in text for w in [
        "air conditioner", "classroom ac", "fan", "door",
        "bench", "chair", "projector", "broken", "damaged",
        "repair", "furniture", "roof", "window"
    ]):
        return "Maintenance Department"

    # Model category fallback
    if any(w in cat for w in ["sanitation", "clean", "housekeeping"]):
        return "Housekeeping Department"

    if any(w in cat for w in ["water", "plumbing"]):
        return "Plumbing Department"

    if any(w in cat for w in [
        "internet", "network", "computer", "technical", "it"
    ]):
        return "IT Department"

    if "electric" in cat:
        return "Electrical Department"

    if any(w in cat for w in ["library", "book"]):
        return "Library Department"

    if "hostel" in cat:
        return "Hostel Department"

    if "security" in cat:
        return "Security Department"

    if "transport" in cat or "bus" in cat:
        return "Transport Department"

    if any(w in cat for w in ["road", "civil", "building"]):
        return "Civil Department"

    if any(w in cat for w in ["maintenance", "classroom", "repair"]):
        return "Maintenance Department"

    if any(w in cat for w in ["academic", "laboratory", "lab"]):
        return "Academic/Lab Department"

    return "Administration Department"


# =====================================
# HOME
# =====================================
@app.route("/")
def home():
    return render_template("home.html")


# =====================================
# ABOUT
# =====================================
@app.route("/about")
def about():
    return render_template("about.html")


# =====================================
# STUDENT REGISTRATION
# =====================================
@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        department = request.form.get("department", "").strip()
        password = request.form.get("password", "")

        if not all([name, email, department, password]):
            return "Please fill in all fields.", 400

        conn = get_db_connection()

        try:
            conn.execute("""
                INSERT INTO students
                (name, email, department, password)
                VALUES (?, ?, ?, ?)
            """, (
                name,
                email,
                department,
                generate_password_hash(password)
            ))

            conn.commit()

        except sqlite3.IntegrityError:
            return (
                '<h2>Email already registered.</h2>'
                '<a href="/login">Please Login</a>'
            ), 409

        finally:
            conn.close()

        return redirect(url_for("login"))

    return render_template("register.html")


# =====================================
# STUDENT LOGIN
# =====================================
@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = get_db_connection()

        try:
            student = conn.execute("""
                SELECT *
                FROM students
                WHERE email = ?
            """, (email,)).fetchone()

        finally:
            conn.close()

        if student and check_password_hash(
            student["password"], password
        ):

            session.clear()

            session["student_email"] = student["email"]
            session["student_name"] = student["name"]
            session["student_department"] = student["department"]

            return redirect(url_for("dashboard"))

        return (
            '<h2>Invalid Email or Password</h2>'
            '<a href="/login">Try Again</a>'
        ), 401

    return render_template("login.html")


# =====================================
# MANAGEMENT REGISTRATION
# =====================================
@app.route("/management-register", methods=["GET", "POST"])
def management_register():

    if request.method == "POST":

        name = request.form.get("name", "").strip()
        email = request.form.get("email", "").strip().lower()
        department = request.form.get("department", "").strip()
        password = request.form.get("password", "")

        if not all([name, email, department, password]):
            return "Please fill in all fields.", 400

        conn = get_db_connection()

        try:
            conn.execute("""
                INSERT INTO management
                (name, email, department, password)
                VALUES (?, ?, ?, ?)
            """, (
                name,
                email,
                department,
                generate_password_hash(password)
            ))

            conn.commit()

        except sqlite3.IntegrityError:
            return (
                '<h2>This email is already registered.</h2>'
                '<a href="/admin-login">Go to Login</a>'
            ), 409

        finally:
            conn.close()

        return redirect(url_for("management_login"))

    return render_template("management_register.html")


# =====================================
# MANAGEMENT LOGIN
# =====================================
@app.route("/admin-login", methods=["GET", "POST"])
def management_login():

    if session.get("management_logged_in"):
        return redirect(url_for("admin_dashboard"))

    if request.method == "POST":

        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        conn = get_db_connection()

        try:
            management = conn.execute("""
                SELECT *
                FROM management
                WHERE email = ?
            """, (email,)).fetchone()

        finally:
            conn.close()

        if management and check_password_hash(
            management["password"], password
        ):

            session.clear()

            session["management_logged_in"] = True
            session["management_email"] = management["email"]
            session["management_name"] = management["name"]
            session["management_department"] = management["department"]

            return redirect(url_for("admin_dashboard"))

        return (
            '<h2>Invalid Management Email or Password</h2>'
            '<a href="/admin-login">Try Again</a>'
        ), 401

    return render_template("management_login.html")


# =====================================
# LOGIN CHECKS
# =====================================
def management_required():
    return bool(session.get("management_logged_in"))


# =====================================
# STUDENT LOGOUT
# =====================================
@app.route("/logout")
def logout():
    session.clear()
    return redirect(url_for("home"))


# =====================================
# MANAGEMENT LOGOUT
# =====================================
@app.route("/admin-logout")
def admin_logout():
    session.clear()
    return redirect(url_for("home"))


@app.route("/management-logout")
def management_logout():
    session.clear()
    return redirect(url_for("management_login"))


# =====================================
# STUDENT DASHBOARD
# =====================================
@app.route("/dashboard")
def dashboard():

    if "student_email" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()

    try:
        complaints = conn.execute("""
            SELECT id, complaint_id, complaint, category,
                   priority, department, status, created_at,
                   resolution_proof
            FROM complaints
            WHERE student_email = ?
            ORDER BY id DESC
        """, (session["student_email"],)).fetchall()

    finally:
        conn.close()

    return render_template(
        "dashboard.html",
        complaints=complaints
    )


# =====================================
# SUBMIT COMPLAINT
# =====================================
@app.route("/complaint", methods=["GET", "POST"])
def complaint():

    if "student_email" not in session:
        return redirect(url_for("login"))

    if request.method == "POST":

        complaint_text = request.form.get(
            "complaint", ""
        ).strip()

        if not complaint_text:
            return render_template("complaint.html"), 400

        # AI category prediction
        if model is not None:
            try:
                category = str(model.predict([complaint_text])[0])
            except Exception as error:
                print("AI prediction error:", error)
                category = "General Complaint"
        else:
            category = "General Complaint"

        department = get_department(complaint_text, category)

        text_lower = complaint_text.lower()

        urgent_words = [
            "emergency", "urgent", "danger", "fire",
            "electric shock", "short circuit", "accident",
            "unsafe", "serious"
        ]

        priority = (
            "High"
            if any(word in text_lower for word in urgent_words)
            else "Normal"
        )

        complaint_id = "CMP-" + uuid.uuid4().hex[:8].upper()

        created_at = datetime.now().strftime(
            "%Y-%m-%d %H:%M:%S"
        )

        conn = get_db_connection()

        try:
            conn.execute("""
                INSERT INTO complaints (
                    complaint_id,
                    student_email,
                    complaint,
                    category,
                    priority,
                    department,
                    status,
                    created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (
                complaint_id,
                session["student_email"],
                complaint_text,
                category,
                priority,
                department,
                "Pending",
                created_at
            ))

            conn.commit()

        finally:
            conn.close()

        return render_template(
            "result.html",
            complaint=complaint_text,
            category=category,
            department=department,
            priority=priority,
            complaint_id=complaint_id
        )

    return render_template("complaint.html")


# =====================================
# STUDENT DEPARTMENT COMPLAINTS
# =====================================
@app.route(
    "/department/<department_name>",
    endpoint="department_complaints"
)
def show_department_complaints(department_name):

    if "student_email" not in session:
        return redirect(url_for("login"))

    department_name = department_name.replace(
        "-", " "
    ).strip()

    conn = get_db_connection()

    try:
        complaints = conn.execute("""
            SELECT id, complaint_id, complaint, category,
                   priority, department, status, created_at,
                   resolution_proof
            FROM complaints
            WHERE LOWER(TRIM(department)) = LOWER(?)
              AND student_email = ?
            ORDER BY id DESC
        """, (
            department_name,
            session["student_email"]
        )).fetchall()

    finally:
        conn.close()

    return render_template(
        "department.html",
        complaints=complaints,
        department=department_name
    )


# =====================================
# ALL MANAGEMENT COMPLAINT RECORDS
# =====================================
@app.route("/admin/records")
def complaint_records():

    if not management_required():
        return redirect(url_for("management_login"))

    conn = get_db_connection()

    try:
        complaints = conn.execute("""
            SELECT id, complaint_id, student_email, complaint,
                   category, priority, department, status,
                   created_at, resolution_proof
            FROM complaints
            ORDER BY id DESC
        """).fetchall()

    finally:
        conn.close()

    return render_template(
        "complaint_records.html",
        complaints=complaints
    )


# =====================================
# TRACK COMPLAINTS
# =====================================
@app.route("/track-complaints")
def track_complaints():

    if "student_email" not in session:
        return redirect(url_for("login"))

    conn = get_db_connection()

    try:
        complaints = conn.execute("""
            SELECT *
            FROM complaints
            WHERE student_email = ?
            ORDER BY created_at DESC
        """, (session["student_email"],)).fetchall()

    finally:
        conn.close()

    return render_template(
        "track_complaints.html",
        complaints=complaints
    )


# =====================================
# MANAGEMENT DASHBOARD
# =====================================
@app.route("/admin")
def admin_dashboard():

    if not management_required():
        return redirect(url_for("management_login"))

    departments = [
        "Academic/Lab Department",
        "IT Department",
        "Electrical Department",
        "Maintenance Department",
        "Housekeeping Department",
        "Library Department",
        "Hostel Department",
        "Security Department",
        "Transport Department",
        "Administration Department",
        "Plumbing Department",
        "Civil Department",
        "General Administration"
    ]

    selected_department = request.args.get(
        "department", ""
    ).strip()

    department_counts = {
        department: 0 for department in departments
    }

    conn = get_db_connection()

    try:
        # IMPORTANT:
        # Do not automatically change complaint departments here.
        # Keep the department assigned when the complaint was submitted.

        rows = conn.execute("""
            SELECT TRIM(department) AS department,
                   COUNT(*) AS total
            FROM complaints
            WHERE department IS NOT NULL
              AND TRIM(department) != ''
            GROUP BY TRIM(department)
        """).fetchall()

        for row in rows:

            name = row["department"]

            if name not in departments:
                departments.append(name)
                department_counts[name] = 0

            department_counts[name] = row["total"]

        if selected_department and selected_department not in departments:
            selected_department = ""

        total = conn.execute(
            "SELECT COUNT(*) AS count FROM complaints"
        ).fetchone()["count"]

        pending = conn.execute(
            "SELECT COUNT(*) AS count FROM complaints WHERE status = 'Pending'"
        ).fetchone()["count"]

        resolved = conn.execute(
            "SELECT COUNT(*) AS count FROM complaints WHERE status = 'Resolved'"
        ).fetchone()["count"]

        if selected_department:

            complaints = conn.execute("""
                SELECT id, complaint_id, student_email,
                       complaint, category, priority,
                       department, status, created_at,
                       resolution_proof
                FROM complaints
                WHERE TRIM(department) = ?
                ORDER BY id DESC
            """, (selected_department,)).fetchall()

        else:
            complaints = []

    finally:
        conn.close()

    return render_template(
        "admin_dashboard.html",
        complaints=complaints,
        total=total,
        pending=pending,
        resolved=resolved,
        departments=departments,
        department_counts=department_counts,
        selected_department=selected_department
    )


# =====================================
# UPDATE COMPLAINT STATUS
# =====================================
@app.route(
    "/update-status/<int:complaint_db_id>",
    methods=["POST"]
)
def update_status(complaint_db_id):

    if not management_required():
        return redirect(url_for("management_login"))

    new_status = request.form.get(
        "status", ""
    ).strip()

    if new_status not in [
        "Pending", "In Progress", "Resolved"
    ]:
        flash("Invalid complaint status.", "error")
        return redirect(url_for("admin_dashboard"))

    conn = get_db_connection()

    try:
        complaint = conn.execute("""
            SELECT department
            FROM complaints
            WHERE id = ?
        """, (complaint_db_id,)).fetchone()

        if not complaint:
            return "Complaint not found.", 404

        management_department = get_management_department(conn)

        if not department_matches(
            complaint["department"],
            management_department
        ):
            return "Unauthorized department.", 403

        conn.execute("""
            UPDATE complaints
            SET status = ?
            WHERE id = ?
        """, (new_status, complaint_db_id))

        conn.commit()

        department = complaint["department"]

    finally:
        conn.close()

    flash("Complaint status updated successfully!", "success")

    return redirect(
        url_for(
            "admin_dashboard",
            department=department
        )
    )

# =====================================
# UPLOAD RESOLUTION PROOF
# =====================================
@app.route(
    "/upload-proof/<int:complaint_db_id>",
    methods=["POST"]
)
def upload_proof(complaint_db_id):

    if not management_required():
        return redirect(url_for("management_login"))

    file = request.files.get("proof_image")

    if not file or not file.filename:
        flash("Please select an image.", "error")
        return redirect(url_for("admin_dashboard"))

    filename = secure_filename(file.filename)

    if "." not in filename:
        flash("Invalid image file.", "error")
        return redirect(url_for("admin_dashboard"))

    extension = filename.rsplit(".", 1)[1].lower()

    if extension not in ALLOWED_EXTENSIONS:
        flash("Only PNG, JPG, JPEG and WEBP images are allowed.", "error")
        return redirect(url_for("admin_dashboard"))

    conn = get_db_connection()

    try:
        # Find complaint
        complaint = conn.execute("""
            SELECT *
            FROM complaints
            WHERE id = ?
        """, (complaint_db_id,)).fetchone()

        if not complaint:
            flash("Complaint not found.", "error")
            return redirect(url_for("admin_dashboard"))

        # Find management account
        management = conn.execute("""
            SELECT *
            FROM management
            WHERE LOWER(email) = LOWER(?)
        """, (session.get("management_email"),)).fetchone()

        if not management:
            flash("Management account not found. Please login again.", "error")
            return redirect(url_for("management_login"))

        complaint_department = complaint["department"]
        management_department = management["department"]

        # FIX: Old management accounts may have blank department.
        # Assign the complaint department to that account once.
        if not str(management_department or "").strip():

            conn.execute("""
                UPDATE management
                SET department = ?
                WHERE LOWER(email) = LOWER(?)
            """, (
                complaint_department,
                session.get("management_email")
            ))

            conn.commit()

            management_department = complaint_department

            session["management_department"] = complaint_department

        # Verify department ownership
        if not department_matches(
            complaint_department,
            management_department
        ):
            flash(
                "This complaint belongs to "
                + str(complaint_department)
                + ". Your account belongs to "
                + str(management_department)
                + ".",
                "error"
            )
            return redirect(
                url_for(
                    "admin_dashboard",
                    department=complaint_department
                )
            )

        # Save image
        unique_filename = (
            f"proof_{complaint_db_id}_"
            f"{uuid.uuid4().hex[:8]}.{extension}"
        )

        file_path = UPLOAD_FOLDER / unique_filename
        file.save(str(file_path))

        # Save proof and mark complaint resolved
        conn.execute("""
            UPDATE complaints
            SET resolution_proof = ?,
                status = 'Resolved'
            WHERE id = ?
        """, (
            unique_filename,
            complaint_db_id
        ))

        conn.commit()

        department = complaint_department

        flash(
            "Image uploaded successfully! Complaint marked as Resolved.",
            "success"
        )

    except Exception as error:
        conn.rollback()
        print("UPLOAD ERROR:", error)
        flash("Image upload failed. Please try again.", "error")
        return redirect(url_for("admin_dashboard"))

    finally:
        conn.close()

    return redirect(
        url_for(
            "admin_dashboard",
            department=department
        )
    )


# =====================================
# START APPLICATION
# =====================================
if __name__ == "__main__":
    init_db()
    app.run(debug=True)