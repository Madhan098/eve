from flask import render_template, request, jsonify, session, redirect, url_for, flash, send_from_directory
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from app import app, db
from models import User, OTP, Invitation, Template, EventType, RSVP
from utils import send_otp_email, generate_otp
from datetime import datetime, timedelta
import json
import random
import string
import os

# Helper function to check authentication
def is_authenticated():
    return 'user_id' in session

@app.route('/')
def index():
    if is_authenticated():
        return redirect(url_for('dashboard'))
    return render_template('index.html')

@app.route('/auth')
def auth():
    if is_authenticated():
        return redirect(url_for('dashboard'))
    return render_template('auth/login.html')

@app.route('/register', methods=['POST'])
def register():
    try:
        data = request.form
        
        # Check if user already exists
        if User.query.filter_by(email=data['email']).first():
            flash('Email already registered', 'error')
            return redirect(url_for('auth'))
        
        if User.query.filter_by(mobile=data['mobile']).first():
            flash('Mobile number already registered', 'error')
            return redirect(url_for('auth'))
        
        # Create new user
        user = User(
            name=data['name'],
            mobile=data['mobile'],
            email=data['email'],
            password_hash=generate_password_hash(data['password'])
        )
        db.session.add(user)
        db.session.commit()
        
        # Generate and send OTP
        otp_code = generate_otp()
        otp = OTP(
            email=data['email'],
            otp_code=otp_code,
            expires_at=datetime.utcnow() + timedelta(minutes=10)
        )
        db.session.add(otp)
        db.session.commit()
        
        # Send OTP email (in development, this will print to console)
        send_otp_email(data['email'], otp_code)
        
        session['temp_email'] = data['email']
        session['temp_otp'] = otp_code  # For development only
        
        flash(f'OTP sent to your email. For development: {otp_code}', 'success')
        return redirect(url_for('verify_otp'))
        
    except Exception as e:
        app.logger.error(f"Registration error: {str(e)}")
        db.session.rollback()
        flash(f'Registration failed: {str(e)}', 'error')
        return redirect(url_for('auth'))

@app.route('/login', methods=['POST'])
def login():
    try:
        data = request.form
        
        user = User.query.filter_by(email=data['email']).first()
        
        if user and check_password_hash(user.password_hash, data['password']):
            if not user.is_verified:
                # Generate and send OTP for verification
                otp_code = generate_otp()
                otp = OTP(
                    email=data['email'],
                    otp_code=otp_code,
                    expires_at=datetime.utcnow() + timedelta(minutes=10)
                )
                db.session.add(otp)
                db.session.commit()
                
                send_otp_email(data['email'], otp_code)
                
                session['temp_email'] = data['email']
                session['temp_otp'] = otp_code  # For development only
                
                flash(f'Please verify your email. OTP sent. For development: {otp_code}', 'info')
                return redirect(url_for('verify_otp'))
            else:
                session['user_id'] = user.id
                session['user_name'] = user.name
                session['user_email'] = user.email
                flash('Login successful!', 'success')
                return redirect(url_for('dashboard'))
        else:
            flash('Invalid email or password', 'error')
            return redirect(url_for('auth'))
            
    except Exception as e:
        app.logger.error(f"Login error: {str(e)}")
        flash('Login failed. Please try again.', 'error')
        return redirect(url_for('auth'))

@app.route('/verify-otp')
def verify_otp():
    if 'temp_email' not in session:
        flash('Please register or login first', 'error')
        return redirect(url_for('auth'))
    return render_template('auth/verify_otp.html', email=session['temp_email'])

@app.route('/verify-otp', methods=['POST'])
def verify_otp_post():
    try:
        data = request.form
        otp_code = data['otp']
        email = session.get('temp_email')
        
        if not email:
            flash('Session expired. Please try again.', 'error')
            return redirect(url_for('auth'))
        
        # Find valid OTP
        otp = OTP.query.filter_by(
            email=email,
            otp_code=otp_code,
            is_used=False
        ).filter(OTP.expires_at > datetime.utcnow()).first()
        
        if not otp:
            flash('Invalid or expired OTP', 'error')
            return redirect(url_for('verify_otp'))
        
        # Mark OTP as used
        otp.is_used = True
        
        # Mark user as verified
        user = User.query.filter_by(email=email).first()
        if user:
            user.is_verified = True
            session['user_id'] = user.id
            session['user_name'] = user.name
            session['user_email'] = user.email
        
        db.session.commit()
        
        # Clear temporary session data
        session.pop('temp_email', None)
        session.pop('temp_otp', None)
        
        flash('Email verified successfully!', 'success')
        return redirect(url_for('dashboard'))
        
    except Exception as e:
        app.logger.error(f"OTP verification error: {str(e)}")
        flash('Verification failed. Please try again.', 'error')
        return redirect(url_for('verify_otp'))

@app.route('/dashboard')
def dashboard():
    if not is_authenticated():
        flash('Please login to continue', 'error')
        return redirect(url_for('auth'))
    
    user_id = session['user_id']
    invitations = Invitation.query.filter_by(user_id=user_id).order_by(Invitation.created_at.desc()).all()
    
    return render_template('dashboard/dashboard.html', invitations=invitations)

@app.route('/create-invitation')
def create_invitation():
    if not is_authenticated():
        flash('Please login to continue', 'error')
        return redirect(url_for('auth'))
    
    event_types = EventType.query.filter_by(is_active=True).order_by(EventType.sort_order).all()
    return render_template('invitation/create.html', event_types=event_types)

@app.route('/create-invitation', methods=['POST'])
def create_invitation_post():
    if not is_authenticated():
        flash('Please login to continue', 'error')
        return redirect(url_for('auth'))
    
    try:
        data = request.form
        
        # Handle file uploads
        main_image_filename = None
        gallery_image_filenames = []
        
        # Handle main image upload
        if 'mainImage' in request.files and request.files['mainImage'].filename:
            main_image = request.files['mainImage']
            if main_image and main_image.filename:
                main_image_filename = secure_filename(f"{session['user_id']}_{datetime.utcnow().timestamp()}_{main_image.filename}")
                os.makedirs('uploads', exist_ok=True)
                main_image.save(os.path.join('uploads', main_image_filename))
        
        # Handle gallery images upload
        if 'galleryImages' in request.files:
            gallery_images = request.files.getlist('galleryImages')
            for i, image in enumerate(gallery_images):
                if image and image.filename:
                    filename = secure_filename(f"{session['user_id']}_{datetime.utcnow().timestamp()}_{i}_{image.filename}")
                    os.makedirs('uploads', exist_ok=True)
                    image.save(os.path.join('uploads', filename))
                    gallery_image_filenames.append(filename)
        
        # Store event data in session
        event_data = {
            'eventType': data['eventType'],
            'religiousType': data['religiousType'],
            'familyName': data['familyName'],
            'eventTitle': data['eventTitle'],
            'eventDate': data['eventDate'],
            'eventTime': data['eventTime'],
            'venue': data['venue'],
            'address': data['address'],
            'description': data.get('description', ''),
            'hostName': data['hostName'],
            'contactPhone': data.get('contactPhone', ''),
            'contactEmail': data.get('contactEmail', ''),
            'mainImage': main_image_filename,
            'galleryImages': gallery_image_filenames
        }
        
        session['event_data'] = event_data
        
        return redirect(url_for('select_template'))
        
    except Exception as e:
        app.logger.error(f"Create invitation error: {str(e)}")
        flash('Failed to create invitation. Please try again.', 'error')
        return redirect(url_for('create_invitation'))

@app.route('/select-template')
def select_template():
    if not is_authenticated() or 'event_data' not in session:
        flash('Please create an invitation first', 'error')
        return redirect(url_for('create_invitation'))
    
    event_type = session['event_data']['eventType']
    religious_type = session['event_data']['religiousType']
    templates = Template.query.filter_by(
        event_type=event_type, 
        religious_type=religious_type,
        is_active=True
    ).all()
    
    return render_template('invitation/select_template.html', 
                         templates=templates, 
                         event_data=session['event_data'])

@app.route('/save-invitation', methods=['POST'])
def save_invitation():
    if not is_authenticated() or 'event_data' not in session:
        flash('Please create an invitation first', 'error')
        return redirect(url_for('create_invitation'))
    
    try:
        data = request.form
        template_id = data['template_id']
        
        # Generate unique share URL
        share_url = ''.join(
            random.choices(string.ascii_letters + string.digits, k=20)
        )
        
        invitation = Invitation(
            user_id=session['user_id'],
            event_type=session['event_data']['eventType'],
            religious_type=session['event_data']['religiousType'],
            family_name=session['event_data']['familyName'],
            main_image=session['event_data'].get('mainImage'),
            gallery_images=json.dumps(session['event_data'].get('galleryImages', [])),
            event_data=json.dumps(session['event_data']),
            template_id=template_id,
            share_url=share_url
        )
        
        db.session.add(invitation)
        db.session.commit()
        
        # Update template usage count
        template = Template.query.get(template_id)
        if template:
            template.usage_count += 1
            db.session.commit()
        
        # Clear session data
        session.pop('event_data', None)
        
        flash('Invitation created successfully!', 'success')
        return redirect(url_for('view_invitation_manage', invitation_id=invitation.id))
        
    except Exception as e:
        app.logger.error(f"Save invitation error: {str(e)}")
        flash('Failed to save invitation. Please try again.', 'error')
        return redirect(url_for('select_template'))

@app.route('/invitation/<share_url>')
def view_invitation(share_url):
    invitation = Invitation.query.filter_by(share_url=share_url, is_active=True).first_or_404()
    
    # Increment view count
    invitation.view_count += 1
    db.session.commit()
    
    event_data = json.loads(invitation.event_data)
    template = Template.query.get(invitation.template_id)
    
    # Check if there's a custom template file for this template
    template_file = None
    if template and template.name == 'Simple Birthday Card':
        template_file = 'invitation/templates/birthday_simple.html'
    else:
        template_file = 'invitation/view.html'
    
    return render_template(template_file,
                         event_data=event_data,
                         template=template,
                         invitation=invitation)

@app.route('/rsvp/<share_url>', methods=['POST'])
def rsvp_response(share_url):
    invitation = Invitation.query.filter_by(share_url=share_url, is_active=True).first_or_404()
    
    try:
        data = request.form
        
        rsvp = RSVP(
            invitation_id=invitation.id,
            guest_name=data['guest_name'],
            guest_email=data.get('guest_email'),
            guest_phone=data.get('guest_phone'),
            response=data['response'],
            guest_count=int(data.get('guest_count', 1)),
            message=data.get('message')
        )
        
        db.session.add(rsvp)
        db.session.commit()
        
        # Mark RSVP as submitted in session
        session[f'rsvp_submitted_{share_url}'] = True
        
        flash('RSVP submitted successfully!', 'success')
        return redirect(url_for('view_invitation', share_url=share_url))
        
    except Exception as e:
        app.logger.error(f"RSVP error: {str(e)}")
        flash('Failed to submit RSVP. Please try again.', 'error')
        return redirect(url_for('view_invitation', share_url=share_url))

@app.route('/manage-invitation/<int:invitation_id>')
def view_invitation_manage(invitation_id):
    if not is_authenticated():
        flash('Please login to continue', 'error')
        return redirect(url_for('auth'))
    
    invitation = Invitation.query.filter_by(id=invitation_id, user_id=session['user_id']).first_or_404()
    event_data = json.loads(invitation.event_data)
    template = Template.query.get(invitation.template_id)
    rsvps = RSVP.query.filter_by(invitation_id=invitation.id).order_by(RSVP.responded_at.desc()).all()
    
    # Calculate RSVP statistics
    rsvp_stats = {
        'total': len(rsvps),
        'yes': len([r for r in rsvps if r.response == 'yes']),
        'no': len([r for r in rsvps if r.response == 'no']),
        'maybe': len([r for r in rsvps if r.response == 'maybe']),
        'total_guests': sum([r.guest_count for r in rsvps if r.response == 'yes'])
    }
    
    return render_template('invitation/manage.html',
                         invitation=invitation,
                         event_data=event_data,
                         template=template,
                         rsvps=rsvps,
                         rsvp_stats=rsvp_stats)

@app.route('/uploads/<filename>')
def uploaded_file(filename):
    return send_from_directory('uploads', filename)

@app.route('/logout')
def logout():
    session.clear()
    flash('Logged out successfully!', 'success')
    return redirect(url_for('index'))



@app.route('/test-email')
def test_email():
    """Debug route to test email sending"""
    from utils import send_otp_email
    import random
    
    test_otp = str(random.randint(100000, 999999))
    test_email = "jmadhan087@mail.com"  # Use your email for testing
    
    print(f"Testing email send to: {test_email}")
    print(f"Test OTP: {test_otp}")
    
    try:
        result = send_otp_email(test_email, test_otp)
        return f"Email test result: {result}<br>Check console logs for details.<br>Test OTP was: {test_otp}"
    except Exception as e:
        return f"Email test failed: {str(e)}<br>Check console logs for details."

@app.route('/verify-direct/<email>/<otp>')
def verify_direct(email, otp):
    """Direct verification route for testing when email doesn't arrive"""
    try:
        # Check if user exists in session
        if 'pending_otp' in session and session.get('pending_email') == email:
            stored_otp = session['pending_otp']
            if stored_otp == otp:
                # Mark user as verified
                user = User.query.filter_by(email=email).first()
                if user:
                    user.is_verified = True
                    db.session.commit()
                    
                    # Clear session data
                    session.pop('pending_otp', None)
                    session.pop('pending_email', None)
                    session.pop('pending_user_id', None)
                    
                    # Log user in
                    session['user_id'] = user.id
                    session['is_authenticated'] = True
                    
                    flash('Email verified successfully! You are now logged in.', 'success')
                    return redirect(url_for('dashboard'))
                else:
                    return "User not found", 404
            else:
                return f"Invalid OTP. Expected: {stored_otp}, Got: {otp}", 400
        else:
            return "No pending verification found", 400
            
    except Exception as e:
        return f"Verification error: {str(e)}", 500
