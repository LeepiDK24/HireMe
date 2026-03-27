import os
import csv
import io
from datetime import datetime, timedelta
from functools import wraps

from flask import Flask, request, jsonify, send_file, Response
from flask_jwt_extended import create_access_token, jwt_required, get_jwt_identity, get_jwt
from flask_mail import Message

from config import Config
from extensions import db, login_manager, jwt, cache, cors, mail
from models import User, Student, Company, PlacementDrive, Application
from tasks import make_celery


# ── App Setup ─────────────────────────────────────────────────────────────────

TEMPLATE_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'frontend', 'templates')
STATIC_DIR   = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'frontend', 'public')

app = Flask(__name__, template_folder=TEMPLATE_DIR, static_folder=STATIC_DIR)
app.config.from_object(Config)

os.makedirs(os.path.join(os.path.dirname(__file__), 'instance'), exist_ok=True)

db.init_app(app)
login_manager.init_app(app)
jwt.init_app(app)
cache.init_app(app)
cors.init_app(app, resources={r'/api/*': {'origins': '*'}})
mail.init_app(app)

celery = make_celery(app)


# ── Login Manager ─────────────────────────────────────────────────────────────

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))


# ── Role Guard ────────────────────────────────────────────────────────────────

def role_required(*roles):
    def decorator(f):
        @wraps(f)
        @jwt_required()
        def decorated(*args, **kwargs):
            claims = get_jwt()
            if claims.get('role') not in roles:
                return jsonify({'error': 'Unauthorized'}), 403
            return f(*args, **kwargs)
        return decorated
    return decorator


def get_current_user():
    user_id = get_jwt_identity()
    return User.query.get(int(user_id))


# ── Celery Tasks ──────────────────────────────────────────────────────────────

@celery.task(name='app.send_deadline_reminders')
def send_deadline_reminders():
    with app.app_context():
        tomorrow = datetime.utcnow() + timedelta(days=1)
        now = datetime.utcnow()

        drives = PlacementDrive.query.filter(
            PlacementDrive.status == 'approved',
            PlacementDrive.application_deadline <= tomorrow,
            PlacementDrive.application_deadline >= now
        ).all()

        sent_count = 0

        for drive in drives:
            deadline_str = drive.application_deadline.strftime('%d %B %Y')
            applied_ids = {a.student_id for a in Application.query.filter_by(drive_id=drive.id).all()}
            students = Student.query.filter_by(is_blacklisted=False).all()

            for student in students:
                if student.id in applied_ids:
                    continue

                # Basic eligibility check
                if drive.eligibility_cgpa and drive.eligibility_cgpa > 0:
                    if student.cgpa < drive.eligibility_cgpa:
                        continue
                if drive.eligibility_year and drive.eligibility_year > 0:
                    if student.year != drive.eligibility_year:
                        continue
                if drive.eligibility_branch and drive.eligibility_branch.strip():
                    allowed = [b.strip().lower() for b in drive.eligibility_branch.split(',') if b.strip()]
                    if allowed and student.branch.strip().lower() not in allowed:
                        continue

                html_body = '''
                <!DOCTYPE html>
                <html>
                <head>
                  <style>
                    body {{ font-family: Arial, sans-serif; background: #EAE6DF; margin: 0; padding: 20px; }}
                    .container {{ max-width: 600px; margin: 0 auto; background: #fff; border-radius: 12px; overflow: hidden; }}
                    .header {{ background: #2F4F3E; padding: 28px; text-align: center; }}
                    .header h1 {{ color: #F5F3EF; margin: 0; font-size: 22px; }}
                    .body {{ padding: 28px; }}
                    .body h2 {{ color: #2F4F3E; }}
                    .detail-box {{ background: #F5F3EF; border-left: 4px solid #3E6B4E; border-radius: 8px; padding: 16px; margin: 20px 0; }}
                    .detail-box p {{ margin: 6px 0; color: #1E2A23; font-size: 14px; }}
                    .footer {{ background: #F5F3EF; padding: 16px; text-align: center; font-size: 12px; color: #5F6F64; }}
                  </style>
                </head>
                <body>
                  <div class="container">
                    <div class="header"><h1>HireMe — Deadline Reminder</h1></div>
                    <div class="body">
                      <h2>Hi {name},</h2>
                      <p>The application deadline for the following drive is <strong>tomorrow</strong>!</p>
                      <div class="detail-box">
                        <p><strong>Role:</strong> {title}</p>
                        <p><strong>Company:</strong> {company}</p>
                        <p><strong>Package:</strong> {package}</p>
                        <p><strong>Deadline:</strong> {deadline}</p>
                      </div>
                      <p>Log in to the HireMe portal and apply before it closes.</p>
                    </div>
                    <div class="footer">HireMe Placement Portal — Automated Reminder</div>
                  </div>
                </body>
                </html>
                '''.format(
                    name=student.name,
                    title=drive.job_title,
                    company=drive.company.name,
                    package=drive.package or 'Not specified',
                    deadline=deadline_str
                )

                try:
                    msg = Message(
                        subject='Reminder: ' + drive.job_title + ' at ' + drive.company.name + ' — Deadline Tomorrow!',
                        recipients=[student.user.email],
                        html=html_body
                    )
                    mail.send(msg)
                    sent_count += 1
                except Exception as e:
                    print('[EMAIL ERROR] ' + str(e))

        print('[TASK] Daily reminders done. Emails sent: ' + str(sent_count))
        return 'Reminders sent: ' + str(sent_count)


@celery.task(name='app.send_monthly_report')
def send_monthly_report():
    with app.app_context():
        now = datetime.utcnow()
        month_name = now.strftime('%B %Y')
        report_date = now.strftime('%d %B %Y')

        total_drives      = PlacementDrive.query.count()
        approved_drives   = PlacementDrive.query.filter_by(status='approved').count()
        total_students    = Student.query.count()
        total_companies   = Company.query.count()
        total_apps        = Application.query.count()
        total_selected    = Application.query.filter_by(status='selected').count()
        total_shortlisted = Application.query.filter_by(status='shortlisted').count()
        total_rejected    = Application.query.filter_by(status='rejected').count()
        pending_companies = Company.query.filter_by(approval_status='pending').count()
        pending_drives    = PlacementDrive.query.filter_by(status='pending').count()

        all_drives = PlacementDrive.query.filter_by(status='approved').all()
        top_drives = sorted(all_drives, key=lambda d: len(d.applications), reverse=True)[:5]

        rows = ''
        for d in top_drives:
            selected = sum(1 for a in d.applications if a.status == 'selected')
            rows += (
                '<tr>'
                '<td>' + d.job_title + '</td>'
                '<td>' + d.company.name + '</td>'
                '<td>' + (d.package or '—') + '</td>'
                '<td>' + str(len(d.applications)) + '</td>'
                '<td>' + str(selected) + '</td>'
                '</tr>'
            )
        if not rows:
            rows = '<tr><td colspan="5" style="text-align:center;color:#5F6F64;">No drives yet</td></tr>'

        html_body = '''<!DOCTYPE html>
<html>
<head>
<meta charset="UTF-8">
<style>
  body{font-family:Arial,sans-serif;background:#EAE6DF;margin:0;padding:20px}
  .wrap{max-width:700px;margin:0 auto;background:#fff;border-radius:12px;overflow:hidden;box-shadow:0 4px 20px rgba(0,0,0,.1)}
  .hdr{background:#2F4F3E;padding:30px;text-align:center}
  .hdr h1{color:#F5F3EF;margin:0;font-size:24px}
  .hdr p{color:rgba(245,243,239,.7);margin:8px 0 0;font-size:13px}
  .bdy{padding:30px}
  h2{color:#2F4F3E;font-size:16px;border-bottom:2px solid #D6D2CB;padding-bottom:6px;margin-top:28px}
  .grid{display:table;width:100%;border-spacing:10px}
  .cell{display:table-cell;background:#F5F3EF;border-left:4px solid #3E6B4E;border-radius:8px;padding:14px;text-align:center;width:25%}
  .cell .v{font-size:26px;font-weight:700;color:#2F4F3E}
  .cell .l{font-size:11px;color:#5F6F64;margin-top:4px}
  table{width:100%;border-collapse:collapse;margin-top:14px;font-size:13px}
  thead th{background:#2F4F3E;color:#F5F3EF;padding:10px;text-align:left}
  tbody td{padding:10px;border-bottom:1px solid #D6D2CB;color:#1E2A23}
  tbody tr:last-child td{border-bottom:none}
  tbody tr:nth-child(even){background:#F5F3EF}
  .ftr{background:#F5F3EF;padding:18px;text-align:center;font-size:12px;color:#5F6F64}
</style>
</head>
<body>
<div class="wrap">
  <div class="hdr">
    <h1>HireMe — Monthly Placement Report</h1>
    <p>''' + month_name + ''' &nbsp;|&nbsp; Generated on ''' + report_date + '''</p>
  </div>
  <div class="bdy">
    <h2>Overview</h2>
    <div class="grid">
      <div class="cell"><div class="v">''' + str(total_drives) + '''</div><div class="l">Total Drives</div></div>
      <div class="cell"><div class="v">''' + str(approved_drives) + '''</div><div class="l">Approved Drives</div></div>
      <div class="cell"><div class="v">''' + str(total_companies) + '''</div><div class="l">Companies</div></div>
      <div class="cell"><div class="v">''' + str(total_students) + '''</div><div class="l">Students</div></div>
    </div>

    <h2>Application Statistics</h2>
    <div class="grid">
      <div class="cell"><div class="v">''' + str(total_apps) + '''</div><div class="l">Total Applications</div></div>
      <div class="cell" style="border-left-color:#065F46;background:#D1FAE5"><div class="v" style="color:#065F46">''' + str(total_selected) + '''</div><div class="l" style="color:#065F46">Selected</div></div>
      <div class="cell" style="border-left-color:#854D0E;background:#FEF9C3"><div class="v" style="color:#854D0E">''' + str(total_shortlisted) + '''</div><div class="l" style="color:#854D0E">Shortlisted</div></div>
      <div class="cell" style="border-left-color:#991B1B;background:#FEE2E2"><div class="v" style="color:#991B1B">''' + str(total_rejected) + '''</div><div class="l" style="color:#991B1B">Rejected</div></div>
    </div>

    <h2>Top Placement Drives</h2>
    <table>
      <thead><tr><th>Job Title</th><th>Company</th><th>Package</th><th>Applicants</th><th>Selected</th></tr></thead>
      <tbody>''' + rows + '''</tbody>
    </table>

    <h2>Pending Actions</h2>
    <table>
      <thead><tr><th>Item</th><th>Count</th></tr></thead>
      <tbody>
        <tr><td>Companies Awaiting Approval</td><td>''' + str(pending_companies) + '''</td></tr>
        <tr><td>Drives Awaiting Approval</td><td>''' + str(pending_drives) + '''</td></tr>
      </tbody>
    </table>
  </div>
  <div class="ftr">
    <p>Auto-generated by HireMe Placement Portal on ''' + report_date + '''</p>
  </div>
</div>
</body>
</html>'''

        try:
            msg = Message(
                subject='HireMe Monthly Placement Report — ' + month_name,
                recipients=[app.config.get('ADMIN_REPORT_EMAIL', app.config['ADMIN_EMAIL'])],
                html=html_body
            )
            mail.send(msg)
            print('[TASK] Monthly report sent.')
        except Exception as e:
            print('[EMAIL ERROR] ' + str(e))

        return 'Monthly report sent'


@celery.task(name='app.export_student_csv')
def export_student_csv(student_id):
    with app.app_context():
        student = Student.query.get(student_id)
        if not student:
            return ''
        apps = Application.query.filter_by(student_id=student_id).all()
        output = io.StringIO()
        writer = csv.writer(output)
        writer.writerow(['Application ID', 'Student ID', 'Student Name',
                         'Company Name', 'Drive Title', 'Status', 'Applied At', 'Package'])
        for a in apps:
            writer.writerow([
                a.id, student_id, student.name,
                a.drive.company.name, a.drive.job_title,
                a.status, a.applied_at.strftime('%Y-%m-%d'),
                a.drive.package or ''
            ])
        return output.getvalue()


# ── Auth Routes ───────────────────────────────────────────────────────────────

@app.route('/api/auth/register', methods=['POST'])
def register():
    data = request.get_json(force=True)
    role     = data.get('role', '')
    email    = data.get('email', '').strip().lower()
    password = data.get('password', '')

    if role not in ('student', 'company'):
        return jsonify({'error': 'Invalid role'}), 400
    if not email or not password:
        return jsonify({'error': 'Email and password required'}), 400
    if len(password) < 6:
        return jsonify({'error': 'Password must be at least 6 characters'}), 400
    if User.query.filter_by(email=email).first():
        return jsonify({'error': 'Email already registered'}), 400

    user = User(email=email, role=role, is_active=True)
    user.set_password(password)
    db.session.add(user)
    db.session.flush()

    if role == 'student':
        name = data.get('name', '').strip()
        if not name:
            db.session.rollback()
            return jsonify({'error': 'Name is required'}), 400
        db.session.add(Student(
            user_id=user.id,
            name=name,
            branch=data.get('branch', '').strip(),
            year=int(data.get('year', 1)),
            cgpa=float(data.get('cgpa', 0.0)),
            phone=data.get('phone', '').strip()
        ))
    else:
        company_name = data.get('company_name', '').strip()
        if not company_name:
            db.session.rollback()
            return jsonify({'error': 'Company name is required'}), 400
        db.session.add(Company(
            user_id=user.id,
            name=company_name,
            hr_contact=data.get('hr_contact', '').strip(),
            website=data.get('website', '').strip(),
            description=data.get('description', '').strip(),
            approval_status='pending'
        ))

    db.session.commit()
    return jsonify({'message': 'Registered successfully'}), 201


@app.route('/api/auth/login', methods=['POST'])
def login():
    data     = request.get_json(force=True)
    email    = data.get('email', '').strip().lower()
    password = data.get('password', '')

    if not email or not password:
        return jsonify({'error': 'Email and password required'}), 400

    user = User.query.filter_by(email=email).first()
    if not user or not user.check_password(password):
        return jsonify({'error': 'Invalid email or password'}), 401
    if not user.is_active:
        return jsonify({'error': 'Account deactivated'}), 403

    extra = {}

    if user.role == 'student':
        student = user.student_profile
        if not student:
            return jsonify({'error': 'Student profile not found'}), 404
        if student.is_blacklisted:
            return jsonify({'error': 'Your account has been blacklisted'}), 403
        extra['student_id'] = student.id

    elif user.role == 'company':
        company = user.company_profile
        if not company:
            return jsonify({'error': 'Company profile not found'}), 404
        if company.is_blacklisted:
            return jsonify({'error': 'Your company has been blacklisted'}), 403
        if company.approval_status == 'pending':
            return jsonify({'error': 'Company registration pending admin approval'}), 403
        if company.approval_status == 'rejected':
            return jsonify({'error': 'Company registration was rejected'}), 403
        extra['company_id'] = company.id

    token = create_access_token(
        identity=str(user.id),
        additional_claims={'role': user.role, **extra},
        expires_delta=timedelta(hours=12)
    )
    return jsonify({'token': token, 'role': user.role, 'email': user.email, **extra}), 200


# ── Admin Routes ──────────────────────────────────────────────────────────────

@app.route('/api/admin/dashboard', methods=['GET'])
@role_required('admin')
def admin_dashboard():
    return jsonify({
        'total_students':    Student.query.count(),
        'total_companies':   Company.query.count(),
        'total_drives':      PlacementDrive.query.count(),
        'total_applications':Application.query.count(),
        'pending_companies': Company.query.filter_by(approval_status='pending').count(),
        'pending_drives':    PlacementDrive.query.filter_by(status='pending').count(),
        'selected_students': Application.query.filter_by(status='selected').count(),
    }), 200


@app.route('/api/admin/companies', methods=['GET'])
@role_required('admin')
def admin_get_companies():
    search = request.args.get('search', '').strip()
    q = Company.query
    if search:
        q = q.filter(Company.name.ilike('%' + search + '%'))
    result = []
    for c in q.order_by(Company.id.desc()).all():
        result.append({
            'id': c.id, 'name': c.name, 'email': c.user.email,
            'hr_contact': c.hr_contact, 'website': c.website,
            'description': c.description, 'approval_status': c.approval_status,
            'is_blacklisted': c.is_blacklisted
        })
    return jsonify(result), 200


@app.route('/api/admin/companies/<int:company_id>/approve', methods=['POST'])
@role_required('admin')
def admin_approve_company(company_id):
    data = request.get_json(force=True)
    action = data.get('action', '')
    if action not in ('approve', 'reject'):
        return jsonify({'error': 'Invalid action'}), 400
    company = Company.query.get(company_id)
    if not company:
        return jsonify({'error': 'Not found'}), 404
    company.approval_status = 'approved' if action == 'approve' else 'rejected'
    db.session.commit()
    cache.clear()
    return jsonify({'message': 'Company ' + action + 'd'}), 200


@app.route('/api/admin/companies/<int:company_id>/blacklist', methods=['POST'])
@role_required('admin')
def admin_blacklist_company(company_id):
    company = Company.query.get(company_id)
    if not company:
        return jsonify({'error': 'Not found'}), 404
    company.is_blacklisted = not company.is_blacklisted
    company.user.is_active = not company.is_blacklisted
    db.session.commit()
    cache.clear()
    return jsonify({'message': 'Done', 'is_blacklisted': company.is_blacklisted}), 200


@app.route('/api/admin/students', methods=['GET'])
@role_required('admin')
def admin_get_students():
    search = request.args.get('search', '').strip()
    q = Student.query
    if search:
        q = q.filter(Student.name.ilike('%' + search + '%'))
    result = []
    for s in q.order_by(Student.id.desc()).all():
        result.append({
            'id': s.id, 'name': s.name, 'email': s.user.email,
            'branch': s.branch, 'year': s.year, 'cgpa': s.cgpa,
            'phone': s.phone, 'is_blacklisted': s.is_blacklisted,
            'is_active': s.user.is_active,
            'total_applications': len(s.applications)
        })
    return jsonify(result), 200


@app.route('/api/admin/students/<int:student_id>/blacklist', methods=['POST'])
@role_required('admin')
def admin_blacklist_student(student_id):
    student = Student.query.get(student_id)
    if not student:
        return jsonify({'error': 'Not found'}), 404
    student.is_blacklisted = not student.is_blacklisted
    student.user.is_active = not student.is_blacklisted
    db.session.commit()
    cache.clear()
    return jsonify({'message': 'Done', 'is_blacklisted': student.is_blacklisted}), 200


@app.route('/api/admin/drives', methods=['GET'])
@role_required('admin')
def admin_get_drives():
    search = request.args.get('search', '').strip()
    q = PlacementDrive.query
    if search:
        q = q.filter(PlacementDrive.job_title.ilike('%' + search + '%'))
    result = []
    for d in q.order_by(PlacementDrive.id.desc()).all():
        result.append({
            'id': d.id, 'job_title': d.job_title,
            'company_name': d.company.name, 'package': d.package,
            'status': d.status,
            'deadline': d.application_deadline.strftime('%Y-%m-%d') if d.application_deadline else '',
            'applicants': len(d.applications),
            'created_at': d.created_at.strftime('%Y-%m-%d')
        })
    return jsonify(result), 200


@app.route('/api/admin/drives/<int:drive_id>/approve', methods=['POST'])
@role_required('admin')
def admin_approve_drive(drive_id):
    data = request.get_json(force=True)
    action = data.get('action', '')
    if action not in ('approve', 'reject'):
        return jsonify({'error': 'Invalid action'}), 400
    drive = PlacementDrive.query.get(drive_id)
    if not drive:
        return jsonify({'error': 'Not found'}), 404
    drive.status = 'approved' if action == 'approve' else 'rejected'
    db.session.commit()
    cache.clear()
    return jsonify({'message': 'Drive ' + action + 'd'}), 200


@app.route('/api/admin/applications', methods=['GET'])
@role_required('admin')
def admin_get_applications():
    result = []
    for a in Application.query.order_by(Application.id.desc()).all():
        result.append({
            'id': a.id, 'student_name': a.student.name,
            'student_id': a.student_id, 'drive_title': a.drive.job_title,
            'company': a.drive.company.name, 'status': a.status,
            'applied_at': a.applied_at.strftime('%Y-%m-%d')
        })
    return jsonify(result), 200


# ── Company Routes ────────────────────────────────────────────────────────────

@app.route('/api/company/dashboard', methods=['GET'])
@role_required('company')
def company_dashboard():
    claims = get_jwt()
    company = Company.query.get(claims.get('company_id'))
    if not company:
        return jsonify({'error': 'Not found'}), 404
    drives = PlacementDrive.query.filter_by(company_id=company.id).order_by(PlacementDrive.id.desc()).all()
    drives_data = [{
        'id': d.id, 'job_title': d.job_title, 'package': d.package,
        'status': d.status,
        'deadline': d.application_deadline.strftime('%Y-%m-%d') if d.application_deadline else '',
        'applicants': len(d.applications),
        'created_at': d.created_at.strftime('%Y-%m-%d')
    } for d in drives]
    return jsonify({
        'company': {
            'id': company.id, 'name': company.name,
            'hr_contact': company.hr_contact,
            'website': company.website, 'description': company.description
        },
        'drives': drives_data,
        'stats': {
            'total_drives': len(drives),
            'total_applicants': sum(len(d.applications) for d in drives),
            'approved_drives': sum(1 for d in drives if d.status == 'approved')
        }
    }), 200


@app.route('/api/company/drives', methods=['POST'])
@role_required('company')
def company_create_drive():
    claims = get_jwt()
    company = Company.query.get(claims.get('company_id'))
    if not company:
        return jsonify({'error': 'Not found'}), 404
    data = request.get_json(force=True)
    job_title = data.get('job_title', '').strip()
    if not job_title:
        return jsonify({'error': 'Job title required'}), 400
    deadline = None
    dl = data.get('application_deadline', '').strip()
    if dl:
        try:
            deadline = datetime.strptime(dl, '%Y-%m-%d')
        except ValueError:
            return jsonify({'error': 'Use YYYY-MM-DD format'}), 400
    drive = PlacementDrive(
        company_id=company.id,
        job_title=job_title,
        job_description=data.get('job_description', '').strip(),
        eligibility_branch=data.get('eligibility_branch', '').strip(),
        eligibility_cgpa=float(data.get('eligibility_cgpa', 0.0)),
        eligibility_year=int(data.get('eligibility_year', 0)),
        application_deadline=deadline,
        package=data.get('package', '').strip(),
        status='pending'
    )
    db.session.add(drive)
    db.session.commit()
    cache.clear()
    return jsonify({'message': 'Drive created, pending approval', 'drive_id': drive.id}), 201


@app.route('/api/company/drives/<int:drive_id>/applications', methods=['GET'])
@role_required('company')
def company_get_applications(drive_id):
    claims = get_jwt()
    drive = PlacementDrive.query.get(drive_id)
    if not drive:
        return jsonify({'error': 'Not found'}), 404
    if drive.company_id != claims.get('company_id'):
        return jsonify({'error': 'Unauthorized'}), 403
    result = []
    for a in Application.query.filter_by(drive_id=drive_id).order_by(Application.id.desc()).all():
        result.append({
            'id': a.id, 'student_id': a.student_id,
            'student_name': a.student.name, 'branch': a.student.branch,
            'year': a.student.year, 'cgpa': a.student.cgpa,
            'phone': a.student.phone, 'resume_url': a.student.resume_url,
            'status': a.status, 'applied_at': a.applied_at.strftime('%Y-%m-%d')
        })
    return jsonify(result), 200


@app.route('/api/company/applications/<int:app_id>/status', methods=['PUT'])
@role_required('company')
def company_update_status(app_id):
    claims = get_jwt()
    application = Application.query.get(app_id)
    if not application:
        return jsonify({'error': 'Not found'}), 404
    if application.drive.company_id != claims.get('company_id'):
        return jsonify({'error': 'Unauthorized'}), 403
    new_status = request.get_json(force=True).get('status', '')
    if new_status not in ('applied', 'shortlisted', 'selected', 'rejected'):
        return jsonify({'error': 'Invalid status'}), 400
    application.status = new_status
    db.session.commit()
    return jsonify({'message': 'Status updated'}), 200


# ── Student Routes ────────────────────────────────────────────────────────────

@app.route('/api/student/profile', methods=['GET'])
@role_required('student')
def student_get_profile():
    claims = get_jwt()
    student = Student.query.get(claims.get('student_id'))
    if not student:
        return jsonify({'error': 'Not found'}), 404
    return jsonify({
        'id': student.id, 'name': student.name,
        'email': student.user.email, 'branch': student.branch,
        'year': student.year, 'cgpa': student.cgpa,
        'phone': student.phone, 'resume_url': student.resume_url
    }), 200


@app.route('/api/student/profile', methods=['PUT'])
@role_required('student')
def student_update_profile():
    claims = get_jwt()
    student = Student.query.get(claims.get('student_id'))
    if not student:
        return jsonify({'error': 'Not found'}), 404
    data = request.get_json(force=True)
    if 'name' in data and data['name'].strip():
        student.name = data['name'].strip()
    if 'branch' in data:
        student.branch = data['branch'].strip()
    if 'year' in data:
        student.year = int(data['year'])
    if 'cgpa' in data:
        student.cgpa = float(data['cgpa'])
    if 'phone' in data:
        student.phone = data['phone'].strip()
    if 'resume_url' in data:
        student.resume_url = data['resume_url'].strip()
    db.session.commit()
    return jsonify({'message': 'Profile updated'}), 200


@app.route('/api/student/drives', methods=['GET'])
@role_required('student')
def student_get_drives():
    claims = get_jwt()
    student = Student.query.get(claims.get('student_id'))
    if not student:
        return jsonify({'error': 'Not found'}), 404
    search = request.args.get('search', '').strip()
    q = PlacementDrive.query.filter_by(status='approved')
    if search:
        q = q.filter(PlacementDrive.job_title.ilike('%' + search + '%'))
    applied_ids = {a.drive_id for a in Application.query.filter_by(student_id=student.id).all()}
    result = []
    for d in q.order_by(PlacementDrive.id.desc()).all():
        eligible = True
        reasons = []
        if d.eligibility_cgpa and d.eligibility_cgpa > 0:
            if student.cgpa < d.eligibility_cgpa:
                eligible = False
                reasons.append('Min CGPA ' + str(d.eligibility_cgpa))
        if d.eligibility_year and d.eligibility_year > 0:
            if student.year != d.eligibility_year:
                eligible = False
                reasons.append('Year ' + str(d.eligibility_year) + ' required')
        if d.eligibility_branch and d.eligibility_branch.strip():
            allowed = [b.strip().lower() for b in d.eligibility_branch.split(',') if b.strip()]
            if allowed and student.branch.strip().lower() not in allowed:
                eligible = False
                reasons.append('Branch: ' + d.eligibility_branch)
        result.append({
            'id': d.id, 'job_title': d.job_title,
            'company_name': d.company.name, 'job_description': d.job_description,
            'eligibility_branch': d.eligibility_branch,
            'eligibility_cgpa': d.eligibility_cgpa,
            'eligibility_year': d.eligibility_year,
            'package': d.package,
            'deadline': d.application_deadline.strftime('%Y-%m-%d') if d.application_deadline else '',
            'created_at': d.created_at.strftime('%Y-%m-%d'),
            'eligible': eligible, 'ineligible_reasons': reasons,
            'already_applied': d.id in applied_ids
        })
    return jsonify(result), 200


@app.route('/api/student/apply/<int:drive_id>', methods=['POST'])
@role_required('student')
def student_apply(drive_id):
    claims = get_jwt()
    student = Student.query.get(claims.get('student_id'))
    if not student:
        return jsonify({'error': 'Not found'}), 404
    drive = PlacementDrive.query.get(drive_id)
    if not drive:
        return jsonify({'error': 'Drive not found'}), 404
    if drive.status != 'approved':
        return jsonify({'error': 'Drive not open'}), 400
    if drive.application_deadline and datetime.utcnow() > drive.application_deadline:
        return jsonify({'error': 'Deadline passed'}), 400
    if drive.eligibility_cgpa and drive.eligibility_cgpa > 0:
        if student.cgpa < drive.eligibility_cgpa:
            return jsonify({'error': 'Min CGPA required: ' + str(drive.eligibility_cgpa)}), 400
    if drive.eligibility_year and drive.eligibility_year > 0:
        if student.year != drive.eligibility_year:
            return jsonify({'error': 'Year ' + str(drive.eligibility_year) + ' only'}), 400
    if drive.eligibility_branch and drive.eligibility_branch.strip():
        allowed = [b.strip().lower() for b in drive.eligibility_branch.split(',') if b.strip()]
        if allowed and student.branch.strip().lower() not in allowed:
            return jsonify({'error': 'Branch not eligible'}), 400
    if Application.query.filter_by(student_id=student.id, drive_id=drive_id).first():
        return jsonify({'error': 'Already applied'}), 400
    db.session.add(Application(student_id=student.id, drive_id=drive_id, status='applied'))
    db.session.commit()
    cache.clear()
    return jsonify({'message': 'Applied successfully'}), 201


@app.route('/api/student/applications', methods=['GET'])
@role_required('student')
def student_get_applications():
    claims = get_jwt()
    student = Student.query.get(claims.get('student_id'))
    if not student:
        return jsonify({'error': 'Not found'}), 404
    result = []
    for a in Application.query.filter_by(student_id=student.id).order_by(Application.id.desc()).all():
        result.append({
            'id': a.id, 'drive_title': a.drive.job_title,
            'company': a.drive.company.name, 'package': a.drive.package,
            'status': a.status, 'applied_at': a.applied_at.strftime('%Y-%m-%d'),
            'deadline': a.drive.application_deadline.strftime('%Y-%m-%d') if a.drive.application_deadline else ''
        })
    return jsonify(result), 200


@app.route('/api/student/export-csv', methods=['POST'])
@role_required('student')
def student_export_csv():
    claims = get_jwt()
    task = export_student_csv.delay(claims.get('student_id'))
    return jsonify({'message': 'Export started', 'task_id': task.id}), 202


@app.route('/api/student/export-csv/status/<task_id>', methods=['GET'])
@role_required('student')
def student_csv_status(task_id):
    from celery.result import AsyncResult
    result = AsyncResult(task_id, app=celery)
    return jsonify({'status': result.state}), 200


@app.route('/api/student/export-csv/download/<task_id>', methods=['GET'])
@role_required('student')
def student_download_csv(task_id):
    from celery.result import AsyncResult
    result = AsyncResult(task_id, app=celery)
    if result.state == 'SUCCESS':
        csv_data = result.result or ''
        return send_file(
            io.BytesIO(csv_data.encode('utf-8')),
            mimetype='text/csv',
            as_attachment=True,
            download_name='my_applications.csv'
        )
    return jsonify({'status': result.state, 'message': 'Not ready yet'}), 202


# ── Serve Frontend ────────────────────────────────────────────────────────────

@app.route('/', defaults={'path': ''})
@app.route('/<path:path>')
def serve_frontend(path):

    # allow static files to be served normally
    if path.startswith('static/'):
        return app.send_static_file(path.replace('static/', ''))

    html_file = os.path.join(app.template_folder, 'index.html')

    with open(html_file, 'r', encoding='utf-8') as f:
        content = f.read()

    return Response(content, mimetype='text/html')

# ── Init DB ───────────────────────────────────────────────────────────────────

def init_db():
    with app.app_context():
        db.create_all()
        if not User.query.filter_by(role='admin').first():
            admin = User(email=app.config['ADMIN_EMAIL'], role='admin', is_active=True)
            admin.set_password(app.config['ADMIN_PASSWORD'])
            db.session.add(admin)
            db.session.commit()
            print('Admin created: ' + app.config['ADMIN_EMAIL'])
        else:
            print('Admin already exists')


if __name__ == '__main__':
    init_db()
    app.run(debug=True, host='0.0.0.0', port=5001)