
from flask import Flask, render_template, request, redirect, url_for, session, flash
import mysql.connector
from mysql.connector import Error
from werkzeug.security import generate_password_hash, check_password_hash
from functools import wraps
from decimal import Decimal, InvalidOperation
from dotenv import load_dotenv
import os

# Load environment variables
load_dotenv()

app = Flask(__name__)
app.secret_key = os.getenv("SECRET_KEY", "construction_inventory_secret_2026")


# --------------------------------------------------
# DATABASE CONNECTION
# --------------------------------------------------

def get_db_connection():
    return mysql.connector.connect(
        host=os.getenv("DB_HOST", "localhost"),
        user=os.getenv("DB_USER", "root"),
        password=os.getenv("DB_PASSWORD", ""),
        database=os.getenv("DB_NAME", "construction_inventory")
    )


# --------------------------------------------------
# CREATE DEFAULT ADMIN
# --------------------------------------------------

def create_default_admin():
    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
            "SELECT admin_id FROM admin WHERE username = %s",
            ("admin",)
        )

        if cursor.fetchone() is None:
            password = generate_password_hash("Admin@123")

            cursor.execute(
                "INSERT INTO admin (username, password) VALUES (%s, %s)",
                ("admin", password)
            )

            conn.commit()
            print("Default admin account created.")

        cursor.close()
        conn.close()

    except Error as e:
        print("Admin setup error:", e)


# --------------------------------------------------
# LOGIN REQUIRED DECORATOR
# --------------------------------------------------

def login_required(route):
    @wraps(route)
    def wrapper(*args, **kwargs):
        if "admin_id" not in session:
            flash("Please login first.", "error")
            return redirect(url_for("login"))

        return route(*args, **kwargs)

    return wrapper


# --------------------------------------------------
# LOGIN
# --------------------------------------------------

@app.route("/", methods=["GET", "POST"])
@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":
        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        try:
            conn = get_db_connection()
            cursor = conn.cursor(dictionary=True)

            cursor.execute(
                "SELECT * FROM admin WHERE username = %s",
                (username,)
            )

            admin = cursor.fetchone()

            cursor.close()
            conn.close()

            if admin and check_password_hash(admin["password"], password):
                session["admin_id"] = admin["admin_id"]
                session["username"] = admin["username"]

                flash("Login successful!", "success")
                return redirect(url_for("dashboard"))

            flash("Invalid username or password.", "error")

        except Error as e:
            flash("Database connection error: " + str(e), "error")

    return render_template("login.html")


# --------------------------------------------------
# DASHBOARD
# --------------------------------------------------

@app.route("/dashboard")
@login_required
def dashboard():

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT COUNT(*) AS total FROM materials")
        total_materials = cursor.fetchone()["total"]

        cursor.execute(
            "SELECT COALESCE(SUM(quantity), 0) AS total FROM materials"
        )
        total_stock = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS total FROM suppliers")
        total_suppliers = cursor.fetchone()["total"]

        cursor.execute("SELECT COUNT(*) AS total FROM sites")
        total_sites = cursor.fetchone()["total"]

        cursor.execute("""
            SELECT COUNT(*) AS total
            FROM materials
            WHERE quantity <= minimum_stock
        """)
        low_stock = cursor.fetchone()["total"]

        cursor.close()
        conn.close()

        return render_template(
            "dashboard.html",
            total_materials=total_materials,
            total_stock=total_stock,
            total_suppliers=total_suppliers,
            total_sites=total_sites,
            low_stock=low_stock
        )

    except Error as e:
        flash("Dashboard error: " + str(e), "error")
        return render_template(
            "dashboard.html",
            total_materials=0,
            total_stock=0,
            total_suppliers=0,
            total_sites=0,
            low_stock=0
        )


# --------------------------------------------------
# MATERIALS MANAGEMENT
# --------------------------------------------------

@app.route("/materials", methods=["GET", "POST"])
@login_required
def materials():

    if request.method == "POST":

        material_name = request.form.get("material_name", "").strip()
        category = request.form.get("category", "").strip()
        unit = request.form.get("unit", "").strip()

        try:
            quantity = Decimal(request.form.get("quantity", "0"))
            unit_price = Decimal(request.form.get("unit_price", "0"))
            minimum_stock = Decimal(request.form.get("minimum_stock", "10"))

            if not material_name or not unit:
                flash("Material name and unit are required.", "error")

            elif min(quantity, unit_price, minimum_stock) < 0:
                flash("Values cannot be negative.", "error")

            else:
                conn = get_db_connection()
                cursor = conn.cursor()

                cursor.execute("""
                    INSERT INTO materials
                    (material_name, category, quantity, unit,
                     unit_price, minimum_stock)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (
                    material_name,
                    category,
                    quantity,
                    unit,
                    unit_price,
                    minimum_stock
                ))

                conn.commit()
                cursor.close()
                conn.close()

                flash("Material added successfully!", "success")
                return redirect(url_for("materials"))

        except (InvalidOperation, ValueError):
            flash("Please enter valid numerical values.", "error")

        except Error as e:
            flash("Error adding material: " + str(e), "error")

    search = request.args.get("search", "").strip()

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT * FROM materials
            WHERE material_name LIKE %s
               OR category LIKE %s
            ORDER BY material_id DESC
        """, (f"%{search}%", f"%{search}%"))

        material_list = cursor.fetchall()

        cursor.close()
        conn.close()

        return render_template(
            "materials.html",
            materials=material_list,
            search=search
        )

    except Error as e:
        flash("Error loading materials: " + str(e), "error")
        return render_template(
            "materials.html",
            materials=[],
            search=search
        )


# --------------------------------------------------
# EDIT MATERIAL
# --------------------------------------------------

# --------------------------------------------------
# EDIT MATERIAL - QUANTITY ONLY
# --------------------------------------------------

@app.route("/materials/edit/<int:material_id>", methods=["GET", "POST"])
@login_required
def edit_material(material_id):

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        if request.method == "POST":

            try:
                quantity = Decimal(request.form.get("quantity", "0"))

                if quantity < 0:
                    flash("Quantity cannot be negative.", "error")

                else:
                    # Check whether material exists
                    cursor.execute("""
                        SELECT material_name
                        FROM materials
                        WHERE material_id = %s
                    """, (material_id,))

                    material = cursor.fetchone()

                    if not material:
                        flash("Material not found.", "error")
                    else:
                        # Update ONLY the quantity
                        cursor.execute("""
                            UPDATE materials
                            SET quantity = %s
                            WHERE material_id = %s
                        """, (quantity, material_id))

                        # Check whether stock is now low
                        check_low_stock(cursor)

                        conn.commit()

                        flash("Material quantity updated successfully!", "success")
                        return redirect(url_for("materials"))

            except (InvalidOperation, ValueError):
                flash("Please enter a valid quantity.", "error")

        # Fetch selected material
        cursor.execute("""
            SELECT *
            FROM materials
            WHERE material_id = %s
        """, (material_id,))

        material = cursor.fetchone()

        if not material:
            flash("Material not found.", "error")
            return redirect(url_for("materials"))

        return render_template(
            "materials.html",
            materials=[],
            material=material,
            search=""
        )

    except Error as e:
        if conn and conn.is_connected():
            conn.rollback()

        flash("Error editing material: " + str(e), "error")
        return redirect(url_for("materials"))

    finally:
        if cursor:
            cursor.close()
        if conn and conn.is_connected():
            conn.close()


# --------------------------------------------------
# DELETE MATERIAL
# --------------------------------------------------

@app.route("/materials/delete/<int:material_id>", methods=["POST"])
@login_required
def delete_material(material_id):

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
            "DELETE FROM materials WHERE material_id=%s",
            (material_id,)
        )

        conn.commit()

        if cursor.rowcount == 0:
            flash("Material not found.", "error")
        else:
            flash("Material deleted successfully!", "success")

        cursor.close()
        conn.close()

    except Error as e:
        if "foreign key constraint" in str(e).lower():
            flash(
                "Cannot delete this material because it is linked to purchases or allocations.",
                "error"
            )
        else:
            flash("Error deleting material: " + str(e), "error")

    return redirect(url_for("materials"))


# --------------------------------------------------
# SUPPLIER MANAGEMENT
# --------------------------------------------------

@app.route("/suppliers", methods=["GET", "POST"])
@login_required
def suppliers():

    if request.method == "POST":

        supplier_name = request.form.get("supplier_name", "").strip()
        phone = request.form.get("phone", "").strip()
        email = request.form.get("email", "").strip()
        address = request.form.get("address", "").strip()

        if not supplier_name:
            flash("Supplier name is required.", "error")

        else:
            try:
                conn = get_db_connection()
                cursor = conn.cursor()

                cursor.execute("""
                    INSERT INTO suppliers
                    (supplier_name, phone, email, address)
                    VALUES (%s, %s, %s, %s)
                """, (supplier_name, phone, email, address))

                conn.commit()
                cursor.close()
                conn.close()

                flash("Supplier added successfully!", "success")
                return redirect(url_for("suppliers"))

            except Error as e:
                flash("Error adding supplier: " + str(e), "error")

    search = request.args.get("search", "").strip()

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("""
            SELECT * FROM suppliers
            WHERE supplier_name LIKE %s
            ORDER BY supplier_id DESC
        """, (f"%{search}%",))

        supplier_list = cursor.fetchall()

        cursor.close()
        conn.close()

        return render_template(
            "suppliers.html",
            suppliers=supplier_list,
            search=search
        )

    except Error as e:
        flash("Error loading suppliers: " + str(e), "error")
        return render_template(
            "suppliers.html",
            suppliers=[],
            search=search
        )



# --------------------------------------------------
# EDIT SUPPLIER
# --------------------------------------------------

@app.route("/suppliers/edit/<int:supplier_id>", methods=["GET", "POST"])
@login_required
def edit_supplier(supplier_id):

    conn = None
    cursor = None

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        if request.method == "POST":

            supplier_name = request.form.get("supplier_name", "").strip()
            phone = request.form.get("phone", "").strip()
            email = request.form.get("email", "").strip()
            address = request.form.get("address", "").strip()

            if not supplier_name:
                flash("Supplier name is required.", "error")

            else:
                cursor.execute("""
                    UPDATE suppliers
                    SET supplier_name=%s,
                        phone=%s,
                        email=%s,
                        address=%s
                    WHERE supplier_id=%s
                """, (
                    supplier_name,
                    phone,
                    email,
                    address,
                    supplier_id
                ))

                conn.commit()

                flash("Supplier updated successfully!", "success")
                return redirect(url_for("suppliers"))

        cursor.execute("""
            SELECT *
            FROM suppliers
            WHERE supplier_id=%s
        """, (supplier_id,))

        supplier = cursor.fetchone()

        if not supplier:
            flash("Supplier not found.", "error")
            return redirect(url_for("suppliers"))

        return render_template(
            "suppliers.html",
            supplier=supplier,
            suppliers=[],
            search="",
            username=session.get("username")
        )

    except Error as e:
        if conn and conn.is_connected():
            conn.rollback()

        flash("Error editing supplier: " + str(e), "error")
        return redirect(url_for("suppliers"))

    finally:
        if cursor:
            cursor.close()

        if conn and conn.is_connected():
            conn.close()


# --------------------------------------------------
# DELETE SUPPLIER
# --------------------------------------------------

@app.route("/suppliers/delete/<int:supplier_id>", methods=["POST"])
@login_required
def delete_supplier(supplier_id):

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute(
            "DELETE FROM suppliers WHERE supplier_id=%s",
            (supplier_id,)
        )

        conn.commit()

        if cursor.rowcount == 0:
            flash("Supplier not found.", "error")
        else:
            flash("Supplier deleted successfully!", "success")

        cursor.close()
        conn.close()

    except Error as e:
        if "foreign key constraint" in str(e).lower():
            flash(
                "Cannot delete this supplier because it is linked to purchases.",
                "error"
            )
        else:
            flash("Error deleting supplier: " + str(e), "error")

    return redirect(url_for("suppliers"))

# --------------------------------------------------
# PURCHASE MANAGEMENT
# --------------------------------------------------

@app.route("/purchases", methods=["GET", "POST"])
@login_required
def purchases():

    if request.method == "POST":

        material_id = request.form.get("material_id")
        supplier_id = request.form.get("supplier_id") or None
        purchase_date = request.form.get("purchase_date")

        try:
            quantity = Decimal(request.form.get("quantity", "0"))
            unit_price = Decimal(request.form.get("unit_price", "0"))

            if not material_id or not purchase_date:
                flash("Please select a material and purchase date.", "error")

            elif quantity <= 0 or unit_price < 0:
                flash("Quantity must be positive and price cannot be negative.", "error")

            else:
                total_amount = quantity * unit_price

                conn = get_db_connection()
                conn.start_transaction()
                cursor = conn.cursor()

                # Check material exists
                cursor.execute(
                    "SELECT material_id FROM materials WHERE material_id=%s FOR UPDATE",
                    (material_id,)
                )
                material = cursor.fetchone()

                if not material:
                    raise ValueError("Selected material does not exist.")

                # Record purchase
                cursor.execute("""
                    INSERT INTO purchases
                    (material_id, supplier_id, quantity,
                     unit_price, total_amount, purchase_date)
                    VALUES (%s, %s, %s, %s, %s, %s)
                """, (
                    material_id,
                    supplier_id,
                    quantity,
                    unit_price,
                    total_amount,
                    purchase_date
                ))

                # Increase available stock
                cursor.execute("""
                    UPDATE materials
                    SET quantity = quantity + %s
                    WHERE material_id = %s
                """, (quantity, material_id))

                # Record stock transaction
                cursor.execute("""
                    INSERT INTO stock_transactions
                    (material_id, transaction_type, quantity, description)
                    VALUES (%s, %s, %s, %s)
                """, (
                    material_id,
                    "Purchase",
                    quantity,
                    "Material purchased from supplier"
                ))

                conn.commit()
                cursor.close()
                conn.close()

                flash("Purchase recorded and stock updated successfully!", "success")
                return redirect(url_for("purchases"))

        except (InvalidOperation, ValueError) as e:
            if "conn" in locals() and conn.is_connected():
                conn.rollback()
                conn.close()
            flash(str(e) or "Please enter valid numbers.", "error")

        except Error as e:
            if "conn" in locals() and conn.is_connected():
                conn.rollback()
                conn.close()
            flash("Purchase error: " + str(e), "error")

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT * FROM materials ORDER BY material_name")
        material_list = cursor.fetchall()

        cursor.execute("SELECT * FROM suppliers ORDER BY supplier_name")
        supplier_list = cursor.fetchall()

        cursor.execute("""
            SELECT p.*, m.material_name, m.unit,
                   s.supplier_name
            FROM purchases p
            JOIN materials m ON p.material_id = m.material_id
            LEFT JOIN suppliers s ON p.supplier_id = s.supplier_id
            ORDER BY p.purchase_id DESC
        """)
        purchase_list = cursor.fetchall()

        cursor.close()
        conn.close()

        return render_template(
            "purchases.html",
            materials=material_list,
            suppliers=supplier_list,
            purchases=purchase_list
        )

    except Error as e:
        flash("Error loading purchases: " + str(e), "error")
        return render_template(
            "purchases.html",
            materials=[],
            suppliers=[],
            purchases=[]
        )

# ---------------- CONSTRUCTION SITE MANAGEMENT ----------------

@app.route("/sites", methods=["GET", "POST"])
@login_required
def sites():

    if request.method == "POST":
        site_name = request.form.get("site_name", "").strip()
        location = request.form.get("location", "").strip()
        manager_name = request.form.get("manager_name", "").strip()
        start_date = request.form.get("start_date") or None
        status = request.form.get("status", "Active")

        if not site_name:
            flash("Please enter the site name.", "error")
        else:
            try:
                conn = get_db_connection()
                cursor = conn.cursor()

                cursor.execute("""
                    INSERT INTO sites
                    (site_name, location, manager_name, start_date, status)
                    VALUES (%s, %s, %s, %s, %s)
                """, (site_name, location, manager_name, start_date, status))

                conn.commit()
                cursor.close()
                conn.close()

                flash("Construction site added successfully!", "success")
                return redirect(url_for("sites"))

            except Error as e:
                flash("Error adding site: " + str(e), "error")

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT * FROM sites ORDER BY site_id DESC")
        site_list = cursor.fetchall()

        cursor.close()
        conn.close()

        return render_template("sites.html", sites=site_list)

    except Error as e:
        flash("Error loading sites: " + str(e), "error")
        return render_template("sites.html", sites=[])


@app.route("/sites/edit/<int:site_id>", methods=["GET", "POST"])
@login_required
def edit_site(site_id):

    conn = get_db_connection()
    cursor = conn.cursor(dictionary=True)

    if request.method == "POST":
        site_name = request.form.get("site_name", "").strip()
        location = request.form.get("location", "").strip()
        manager_name = request.form.get("manager_name", "").strip()
        start_date = request.form.get("start_date") or None
        status = request.form.get("status", "Active")

        if not site_name:
            flash("Site name is required.", "error")
        else:
            cursor.execute("""
                UPDATE sites
                SET site_name=%s, location=%s, manager_name=%s,
                    start_date=%s, status=%s
                WHERE site_id=%s
            """, (site_name, location, manager_name, start_date, status, site_id))

            conn.commit()
            cursor.close()
            conn.close()

            flash("Site details updated successfully!", "success")
            return redirect(url_for("sites"))

    cursor.execute("SELECT * FROM sites WHERE site_id=%s", (site_id,))
    site = cursor.fetchone()

    cursor.close()
    conn.close()

    if not site:
        flash("Site not found.", "error")
        return redirect(url_for("sites"))

    return render_template("sites.html", sites=[], edit_site=site)


@app.route("/sites/delete/<int:site_id>", methods=["POST"])
@login_required
def delete_site(site_id):

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("DELETE FROM sites WHERE site_id=%s", (site_id,))
        conn.commit()

        cursor.close()
        conn.close()

        flash("Site deleted successfully!", "success")

    except Error:
        if "conn" in locals() and conn.is_connected():
            conn.rollback()
            conn.close()

        flash("This site cannot be deleted because it has material allocations.", "error")

    return redirect(url_for("sites"))

# ---------------- MATERIAL ALLOCATION MANAGEMENT ----------------

@app.route("/allocations", methods=["GET", "POST"])
@login_required
def allocations():

    if request.method == "POST":
        material_id = request.form.get("material_id")
        site_id = request.form.get("site_id")
        allocation_date = request.form.get("allocation_date")
        notes = request.form.get("notes", "").strip()

        try:
            quantity = Decimal(request.form.get("quantity", "0"))

            if not material_id or not site_id or not allocation_date:
                flash("Please fill in all required fields.", "error")

            elif quantity <= 0:
                flash("Allocation quantity must be greater than zero.", "error")

            else:
                conn = get_db_connection()
                conn.start_transaction()
                cursor = conn.cursor(dictionary=True)

                # Check available material stock
                cursor.execute("""
                    SELECT material_name, quantity
                    FROM materials
                    WHERE material_id = %s
                    FOR UPDATE
                """, (material_id,))

                material = cursor.fetchone()

                if not material:
                    raise ValueError("Selected material was not found.")

                if quantity > material["quantity"]:
                    raise ValueError(
                        f"Insufficient stock! Available {material['quantity']}."
                    )

                # Check whether construction site exists
                cursor.execute(
                    "SELECT site_id FROM sites WHERE site_id = %s",
                    (site_id,)
                )

                site = cursor.fetchone()

                if not site:
                    raise ValueError("Selected construction site was not found.")

                # Save allocation
                cursor.execute("""
                    INSERT INTO allocations
                    (material_id, site_id, quantity, allocation_date, notes)
                    VALUES (%s, %s, %s, %s, %s)
                """, (
                    material_id,
                    site_id,
                    quantity,
                    allocation_date,
                    notes
                ))

                # Deduct material from available stock
                cursor.execute("""
                    UPDATE materials
                    SET quantity = quantity - %s
                    WHERE material_id = %s
                """, (quantity, material_id))

                # Record stock transaction
                cursor.execute("""
                    INSERT INTO stock_transactions
                    (material_id, transaction_type, quantity, description)
                    VALUES (%s, %s, %s, %s)
                """, (
                    material_id,
                    "Allocation",
                    quantity,
                    "Material allocated to construction site"
                ))

                conn.commit()
                cursor.close()
                conn.close()

                flash("Material allocated successfully and stock updated!", "success")
                return redirect(url_for("allocations"))

        except (InvalidOperation, ValueError) as e:
            if "conn" in locals() and conn.is_connected():
                conn.rollback()
                conn.close()
            flash(str(e) or "Please enter a valid quantity.", "error")

        except Error as e:
            if "conn" in locals() and conn.is_connected():
                conn.rollback()
                conn.close()
            flash("Allocation error: " + str(e), "error")

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        cursor.execute("SELECT * FROM materials ORDER BY material_name")
        material_list = cursor.fetchall()

        cursor.execute("SELECT * FROM sites ORDER BY site_name")
        site_list = cursor.fetchall()

        cursor.execute("""
            SELECT a.*, m.material_name, m.unit, s.site_name
            FROM allocations a
            JOIN materials m ON a.material_id = m.material_id
            JOIN sites s ON a.site_id = s.site_id
            ORDER BY a.allocation_id DESC
        """)
        allocation_list = cursor.fetchall()

        cursor.close()
        conn.close()

        return render_template(
            "allocations.html",
            materials=material_list,
            sites=site_list,
            allocations=allocation_list
        )

    except Error as e:
        flash("Error loading allocations: " + str(e), "error")
        return render_template(
            "allocations.html",
            materials=[],
            sites=[],
            allocations=[]
        )

# ---------------- NOTIFICATIONS & STOCK ALERTS ----------------

def check_low_stock(cursor):
    cursor.execute("""
        SELECT material_name, quantity, unit, minimum_stock
        FROM materials
        WHERE quantity <= minimum_stock
    """)

    low_stock_items = cursor.fetchall()

    for item in low_stock_items:
        message = (
            f"Low stock alert: {item['material_name']} "
            f"has only {item['quantity']} {item['unit']} remaining. "
            f"Minimum stock level is {item['minimum_stock']}."
        )

        cursor.execute("""
            SELECT notification_id
            FROM notifications
            WHERE message = %s AND is_read = FALSE
            LIMIT 1
        """, (message,))

        existing = cursor.fetchone()

        if not existing:
            cursor.execute("""
                INSERT INTO notifications (message)
                VALUES (%s)
            """, (message,))


@app.route("/notifications")
@login_required
def notifications():

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        # Generate alerts for materials with low stock
        check_low_stock(cursor)
        conn.commit()

        cursor.execute("""
            SELECT *
            FROM notifications
            ORDER BY created_at DESC
        """)

        notification_list = cursor.fetchall()

        cursor.execute("""
            SELECT COUNT(*) AS unread_count
            FROM notifications
            WHERE is_read = FALSE
        """)

        unread_count = cursor.fetchone()["unread_count"]

        cursor.close()
        conn.close()

        return render_template(
            "notifications.html",
            notifications=notification_list,
            unread_count=unread_count
        )

    except Error as e:
        flash("Error loading notifications: " + str(e), "error")
        return render_template(
            "notifications.html",
            notifications=[],
            unread_count=0
        )


@app.route("/notifications/read/<int:notification_id>", methods=["POST"])
@login_required
def mark_notification_read(notification_id):

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("""
            UPDATE notifications
            SET is_read = TRUE
            WHERE notification_id = %s
        """, (notification_id,))

        conn.commit()
        cursor.close()
        conn.close()

        flash("Notification marked as read.", "success")

    except Error as e:
        flash("Error updating notification: " + str(e), "error")

    return redirect(url_for("notifications"))


@app.route("/notifications/read-all", methods=["POST"])
@login_required
def mark_all_notifications_read():

    try:
        conn = get_db_connection()
        cursor = conn.cursor()

        cursor.execute("""
            UPDATE notifications
            SET is_read = TRUE
            WHERE is_read = FALSE
        """)

        conn.commit()
        cursor.close()
        conn.close()

        flash("All notifications marked as read.", "success")

    except Error as e:
        flash("Error updating notifications: " + str(e), "error")

    return redirect(url_for("notifications"))

# ---------------- REPORTS & ANALYTICS ----------------

@app.route("/reports")
@login_required
def reports():

    try:
        conn = get_db_connection()
        cursor = conn.cursor(dictionary=True)

        # Inventory summary
        cursor.execute("""
            SELECT
                COUNT(*) AS total_materials,
                COALESCE(SUM(quantity), 0) AS total_stock,
                COALESCE(SUM(quantity * unit_price), 0) AS inventory_value
            FROM materials
        """)
        inventory = cursor.fetchone()

        # Supplier count
        cursor.execute("SELECT COUNT(*) AS total_suppliers FROM suppliers")
        suppliers = cursor.fetchone()

        # Construction site count
        cursor.execute("SELECT COUNT(*) AS total_sites FROM sites")
        sites = cursor.fetchone()

        # Purchase summary
        cursor.execute("""
            SELECT
                COUNT(*) AS total_purchases,
                COALESCE(SUM(total_amount), 0) AS total_expenditure
            FROM purchases
        """)
        purchase_summary = cursor.fetchone()

        # Allocation summary
        cursor.execute("""
            SELECT
                COUNT(*) AS total_allocations,
                COALESCE(SUM(quantity), 0) AS total_allocated
            FROM allocations
        """)
        allocation_summary = cursor.fetchone()

        # Low stock materials
        cursor.execute("""
            SELECT *
            FROM materials
            WHERE quantity <= minimum_stock
            ORDER BY quantity ASC
        """)
        low_stock = cursor.fetchall()

        # Category-wise inventory
        cursor.execute("""
            SELECT
                COALESCE(category, 'Other') AS category,
                SUM(quantity) AS total_quantity
            FROM materials
            GROUP BY category
            ORDER BY category
        """)
        category_data = cursor.fetchall()

        # Recent purchases
        cursor.execute("""
            SELECT
                p.purchase_date,
                m.material_name,
                p.quantity,
                m.unit,
                p.total_amount,
                s.supplier_name
            FROM purchases p
            JOIN materials m ON p.material_id = m.material_id
            LEFT JOIN suppliers s ON p.supplier_id = s.supplier_id
            ORDER BY p.purchase_id DESC
            LIMIT 10
        """)
        recent_purchases = cursor.fetchall()

        cursor.close()
        conn.close()

        return render_template(
            "reports.html",
            inventory=inventory,
            suppliers=suppliers,
            sites=sites,
            purchase_summary=purchase_summary,
            allocation_summary=allocation_summary,
            low_stock=low_stock,
            category_data=category_data,
            recent_purchases=recent_purchases
        )

    except Error as e:
        if "conn" in locals() and conn.is_connected():
            conn.close()

        flash("Error generating reports: " + str(e), "error")
        return redirect(url_for("dashboard"))


# --------------------------------------------------
# LOGOUT
# --------------------------------------------------

@app.route("/logout")
def logout():

    session.clear()
    flash("You have been logged out.", "success")

    return redirect(url_for("login"))


# --------------------------------------------------
# RUN APPLICATION
# --------------------------------------------------

if __name__ == "__main__":
    create_default_admin()
    app.run(debug=True)
