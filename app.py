
from flask import Flask, render_template, request, redirect, url_for, session, flash
from database import get_db_connection
from werkzeug.security import generate_password_hash, check_password_hash

app = Flask(__name__)
app.secret_key = "serviceflow_secret_key"


# ---------------- HOME PAGE ----------------

@app.route('/')
def home():
    return render_template('index.html')


# ---------------- REGISTRATION ----------------

@app.route('/register', methods=['GET', 'POST'])
def register():

    if request.method == 'POST':

        name = request.form['name'].strip()
        email = request.form['email'].strip().lower()
        password = generate_password_hash(request.form['password'])
        phone = request.form.get('phone') or request.form.get('provider_phone', '')
        address = request.form.get('address', '')
        role = request.form['role']

        if role not in ['customer', 'provider']:
            flash('Invalid registration role.')
            return redirect(url_for('register'))

        db = get_db_connection()
        cursor = db.cursor()

        try:
            cursor.execute("""
                INSERT INTO users
                (name, email, password, phone, address, role)
                VALUES (%s, %s, %s, %s, %s, %s)
            """, (name, email, password, phone, address, role))

            user_id = cursor.lastrowid

            if role == 'provider':
                cursor.execute("""
                    INSERT INTO providers
                    (user_id, business_name, service_category, location)
                    VALUES (%s, %s, %s, %s)
                """, (
                    user_id,
                    request.form['business_name'],
                    request.form['service_category'],
                    request.form['location']
                ))

            db.commit()
            flash('Registration successful! Please log in.')
            return redirect(url_for('login'))

        except Exception as e:
            db.rollback()
            print("Registration Error:", e)
            flash('Registration failed. This email may already be registered.')

        finally:
            cursor.close()
            db.close()

    return render_template('register.html')


# ---------------- LOGIN ----------------

@app.route('/login', methods=['GET', 'POST'])
def login():

    if request.method == 'POST':

        email = request.form['email'].strip().lower()
        password = request.form['password']

        db = get_db_connection()
        cursor = db.cursor(dictionary=True)

        try:
            cursor.execute(
                "SELECT * FROM users WHERE email = %s",
                (email,)
            )
            user = cursor.fetchone()

        finally:
            cursor.close()
            db.close()

        if user and check_password_hash(user['password'], password):

            session.clear()
            session['user_id'] = user['user_id']
            session['role'] = user['role']
            session['name'] = user['name']

            if user['role'] == 'customer':
                return redirect(url_for('customer_dashboard'))

            elif user['role'] == 'provider':
                return redirect(url_for('provider_dashboard'))

            elif user['role'] == 'admin':
                return redirect(url_for('admin_dashboard'))

        flash('Invalid email or password.')

    return render_template('login.html')



# ---------------- AUTOMATIC PROVIDER ASSIGNMENT ----------------

def assign_unassigned_requests(cursor):
    """Assign pending requests to an approved provider for the same service.

    Providers in the customer's location are preferred. If none are
    available, an approved provider in another location can be assigned.
    Providers with fewer active requests are preferred within each group.
    """
    cursor.execute("""
        SELECT request_id, service_category, address
        FROM service_requests
        WHERE provider_id IS NULL
          AND status = 'Pending'
        ORDER BY created_at ASC, request_id ASC
    """)
    bookings = cursor.fetchall()

    for booking in bookings:
        if isinstance(booking, dict):
            request_id = booking['request_id']
            category = booking['service_category']
            address = booking['address']
        else:
            request_id, category, address = booking

        # Same-location providers rank first. If no provider matches the
        # location, the query still considers approved providers elsewhere.
        cursor.execute("""
            SELECT
                p.provider_id,
                p.location,
                COUNT(sr.request_id) AS active_count,
                CASE
                    WHEN
                        LOWER(TRIM(%s)) LIKE
                            CONCAT('%%', LOWER(TRIM(p.location)), '%%')
                        OR LOWER(TRIM(p.location)) LIKE
                            CONCAT('%%', LOWER(TRIM(%s)), '%%')
                    THEN 0
                    ELSE 1
                END AS location_priority
            FROM providers p
            LEFT JOIN service_requests sr
                ON sr.provider_id = p.provider_id
                AND sr.status IN ('Pending', 'Accepted', 'In Progress')
            WHERE LOWER(TRIM(p.service_category)) = LOWER(TRIM(%s))
              AND p.approval_status = 'Approved'
            GROUP BY p.provider_id, p.location
            ORDER BY
                location_priority ASC,
                active_count ASC,
                p.provider_id ASC
            LIMIT 1
        """, (address, address, category))

        provider = cursor.fetchone()
        if provider:
            provider_id = (
                provider['provider_id']
                if isinstance(provider, dict)
                else provider[0]
            )

            cursor.execute("""
                UPDATE service_requests
                SET provider_id = %s
                WHERE request_id = %s
                  AND provider_id IS NULL
                  AND status = 'Pending'
            """, (provider_id, request_id))


# ---------------- BOOK A SERVICE ----------------

@app.route('/book_service', methods=['GET', 'POST'])
def book_service():

    if 'user_id' not in session or session.get('role') != 'customer':
        return redirect(url_for('login'))

    if request.method == 'POST':
        service_category = request.form['service_category'].strip()
        problem = request.form['problem'].strip()
        address = request.form['address'].strip()
        preferred_date = request.form['preferred_date']

        db = get_db_connection()
        cursor = db.cursor()

        try:
            cursor.execute("""
                INSERT INTO service_requests
                (customer_id, provider_id, service_category,
                 problem, address, preferred_date)
                VALUES (%s, NULL, %s, %s, %s, %s)
            """, (
                session['user_id'],
                service_category,
                problem,
                address,
                preferred_date
            ))

            # Capture this booking's ID immediately after the INSERT.
            request_id = cursor.lastrowid

            # This also processes older pending requests that are still
            # unassigned, not just the booking submitted in this request.
            assign_unassigned_requests(cursor)
            db.commit()

            cursor.execute("""
                SELECT provider_id
                FROM service_requests
                WHERE request_id = %s
            """, (request_id,))
            assigned = cursor.fetchone()

            if assigned and assigned[0] is not None:
                flash('Your service request has been assigned to a provider!')
            else:
                flash(
                    'Your request was saved, but no approved provider is '
                    'currently available for this service. It will be '
                    'assigned when an approved provider becomes available.'
                )

            return redirect(url_for('customer_dashboard'))

        except Exception as e:
            db.rollback()
            print("Booking Error:", e)
            flash('Unable to submit request. Please try again.')

        finally:
            cursor.close()
            db.close()

    return render_template('book_service.html')


# ---------------- CUSTOMER DASHBOARD ----------------

@app.route('/customer_dashboard')
def customer_dashboard():

    if 'user_id' not in session or session.get('role') != 'customer':
        return redirect(url_for('login'))

    db = get_db_connection()
    cursor = db.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                sr.request_id,
                sr.service_category,
                sr.problem,
                sr.address,
                sr.preferred_date,
                sr.status,
                i.invoice_id,
                i.total_amount
            FROM service_requests sr
            LEFT JOIN invoices i ON sr.request_id = i.request_id
            WHERE sr.customer_id = %s
            ORDER BY sr.created_at DESC
        """, (session['user_id'],))

        requests_list = cursor.fetchall()

    finally:
        cursor.close()
        db.close()

    return render_template(
        'customer_dashboard.html',
        requests_list=requests_list
    )


# ---------------- PROVIDER DASHBOARD ----------------

@app.route('/provider_dashboard')
def provider_dashboard():

    if 'user_id' not in session or session.get('role') != 'provider':
        return redirect(url_for('login'))

    db = get_db_connection()
    cursor = db.cursor(dictionary=True)

    try:
        assign_unassigned_requests(cursor)
        db.commit()

        cursor.execute("""
            SELECT provider_id, approval_status
            FROM providers
            WHERE user_id = %s
            ORDER BY provider_id DESC
            LIMIT 1
        """, (session['user_id'],))

        provider = cursor.fetchone()

        if not provider:
            flash('Provider profile not found.')
            return redirect(url_for('logout'))

        if provider['approval_status'] != 'Approved':
            flash('Your provider account is waiting for admin approval.')
            return render_template(
                'provider_dashboard.html',
                requests_list=[],
                approval_status=provider['approval_status']
            )

        cursor.execute("""
            SELECT
                sr.request_id,
                sr.service_category,
                sr.problem,
                sr.address,
                sr.preferred_date,
                sr.status,
                u.name AS customer_name,
                i.invoice_id
            FROM service_requests sr
            JOIN users u ON sr.customer_id = u.user_id
            LEFT JOIN invoices i ON sr.request_id = i.request_id
            WHERE sr.provider_id = %s
            ORDER BY sr.created_at DESC
        """, (provider['provider_id'],))

        requests_list = cursor.fetchall()

    finally:
        cursor.close()
        db.close()

    return render_template(
        'provider_dashboard.html',
        requests_list=requests_list,
        approval_status=provider['approval_status']
    )


# ---------------- UPDATE SERVICE REQUEST ----------------

@app.route('/update_request/<int:request_id>/<status>')
def update_request(request_id, status):

    if 'user_id' not in session or session.get('role') != 'provider':
        return redirect(url_for('login'))

    allowed_statuses = {
        'Accepted': 'Pending',
        'Rejected': 'Pending',
        'In Progress': 'Accepted',
        'Completed': 'In Progress'
    }

    if status not in allowed_statuses:
        flash('Invalid status.')
        return redirect(url_for('provider_dashboard'))

    db = get_db_connection()
    cursor = db.cursor()

    try:
        cursor.execute("""
            SELECT provider_id
            FROM providers
            WHERE user_id = %s
              AND approval_status = 'Approved'
            ORDER BY provider_id DESC
            LIMIT 1
        """, (session['user_id'],))

        provider = cursor.fetchone()

        if not provider:
            flash('Your provider account is not approved.')
            return redirect(url_for('provider_dashboard'))

        provider_id = provider[0]

        cursor.execute("""
            UPDATE service_requests
            SET status = %s
            WHERE request_id = %s
              AND provider_id = %s
              AND status = %s
        """, (
            status,
            request_id,
            provider_id,
            allowed_statuses[status]
        ))

        if cursor.rowcount == 1:
            db.commit()
            flash('Request status updated successfully!')
        else:
            db.rollback()
            flash('Request not found or status cannot be changed.')

    except Exception as e:
        db.rollback()
        print("Request Update Error:", e)
        flash('Unable to update request status.')

    finally:
        cursor.close()
        db.close()

    return redirect(url_for('provider_dashboard'))


# ---------------- GENERATE INVOICE ----------------

@app.route('/generate_invoice/<int:request_id>', methods=['GET', 'POST'])
def generate_invoice(request_id):

    if 'user_id' not in session or session.get('role') != 'provider':
        return redirect(url_for('login'))

    db = get_db_connection()
    cursor = db.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                sr.request_id,
                sr.status,
                sr.service_category,
                sr.problem,
                sr.address,
                u.name AS customer_name
            FROM service_requests sr
            JOIN users u ON sr.customer_id = u.user_id
            JOIN providers p ON sr.provider_id = p.provider_id
            WHERE sr.request_id = %s
              AND p.user_id = %s
              AND p.approval_status = 'Approved'
        """, (request_id, session['user_id']))

        service = cursor.fetchone()

        if not service:
            return "Request not found or not assigned to your account."

        if service['status'] != 'Completed':
            return "Invoice can only be generated after completing the service."

        cursor.execute("""
            SELECT invoice_id
            FROM invoices
            WHERE request_id = %s
        """, (request_id,))

        existing_invoice = cursor.fetchone()

        if existing_invoice:
            return redirect(url_for('view_invoice', request_id=request_id))

        if request.method == 'POST':

            service_charge = request.form.get('service_charge', type=float)

            if service_charge is None or service_charge <= 0:
                return render_template(
                    'invoice.html',
                    service=service,
                    error='Please enter a valid service charge.'
                )

            cursor.execute("""
                INSERT INTO invoices
                (request_id, service_charge, total_amount)
                VALUES (%s, %s, %s)
            """, (request_id, service_charge, service_charge))

            db.commit()

            flash('Invoice generated successfully!')
            return redirect(url_for('view_invoice', request_id=request_id))

        return render_template('invoice.html', service=service)

    except Exception as e:
        db.rollback()
        print("Invoice Error:", e)
        return "Unable to generate invoice. Check the Flask terminal."

    finally:
        cursor.close()
        db.close()


# ---------------- VIEW INVOICE ----------------

@app.route('/view_invoice/<int:request_id>')
def view_invoice(request_id):

    if 'user_id' not in session:
        return redirect(url_for('login'))

    db = get_db_connection()
    cursor = db.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                i.invoice_id,
                i.request_id,
                i.service_charge,
                i.total_amount,
                i.invoice_date,
                sr.service_category,
                sr.problem,
                sr.address,
                u.name AS customer_name,
                sr.customer_id,
                p.user_id AS provider_user_id
            FROM invoices i
            JOIN service_requests sr ON i.request_id = sr.request_id
            JOIN users u ON sr.customer_id = u.user_id
            JOIN providers p ON sr.provider_id = p.provider_id
            WHERE i.request_id = %s
        """, (request_id,))

        invoice = cursor.fetchone()

        if not invoice:
            flash('Invoice not found.')
            return redirect(url_for('customer_dashboard'))

        current_user = session['user_id']
        role = session.get('role')

        if role == 'customer' and invoice['customer_id'] != current_user:
            return "You are not authorized to view this invoice."

        if role == 'provider' and invoice['provider_user_id'] != current_user:
            return "You are not authorized to view this invoice."

        if role not in ['customer', 'provider']:
            return redirect(url_for('login'))

        return render_template('view_invoice.html', invoice=invoice)

    finally:
        cursor.close()
        db.close()


# ---------------- ADMIN DASHBOARD ----------------

@app.route('/admin_dashboard')
def admin_dashboard():

    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))

    db = get_db_connection()
    cursor = db.cursor(dictionary=True)

    try:
        cursor.execute("""
            SELECT
                providers.provider_id,
                users.name,
                users.email,
                providers.business_name,
                providers.service_category,
                providers.location,
                providers.approval_status
            FROM providers
            JOIN users ON providers.user_id = users.user_id
            ORDER BY providers.provider_id DESC
        """)

        providers_list = cursor.fetchall()

    finally:
        cursor.close()
        db.close()

    return render_template(
        'admin_dashboard.html',
        providers_list=providers_list
    )


# ---------------- UPDATE PROVIDER APPROVAL ----------------

@app.route('/update_provider/<int:provider_id>/<status>')
def update_provider(provider_id, status):

    if 'user_id' not in session or session.get('role') != 'admin':
        return redirect(url_for('login'))

    if status not in ['Approved', 'Rejected']:
        flash('Invalid provider status.')
        return redirect(url_for('admin_dashboard'))

    db = get_db_connection()
    cursor = db.cursor()

    try:
        cursor.execute("""
            UPDATE providers
            SET approval_status = %s
            WHERE provider_id = %s
        """, (status, provider_id))

        if cursor.rowcount == 0:
            db.rollback()
            flash('Provider not found.')
        else:
            if status == 'Approved':
                assign_unassigned_requests(cursor)

            db.commit()
            flash('Provider ' + status.lower() + ' successfully!')

    except Exception as e:
        db.rollback()
        print("Provider Update Error:", e)
        flash('Unable to update provider status.')

    finally:
        cursor.close()
        db.close()

    return redirect(url_for('admin_dashboard'))


# ---------------- LOGOUT ----------------

@app.route('/logout')
def logout():

    session.clear()
    flash('You have logged out successfully.')
    return redirect(url_for('login'))


# ---------------- RUN APPLICATION ----------------

if __name__ == '__main__':
    app.run(debug=True)

