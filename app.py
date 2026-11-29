import os
from datetime import datetime, timedelta
from flask import Flask, render_template, request, redirect, url_for, flash, send_from_directory, jsonify
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename
from functools import wraps

app = Flask(__name__)
app.config['SECRET_KEY'] = 'dev-secret-key-123'
app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///study_hub.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = os.path.join(os.path.abspath(os.path.dirname(__file__)), 'uploads')
app.config['MAX_CONTENT_LENGTH'] = 50 * 1024 * 1024  # 50MB limit
app.config['SESSION_PERMANENT'] = True
app.config['PERMANENT_SESSION_LIFETIME'] = timedelta(days=30)

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'

# Ensure upload folder exists
if not os.path.exists(app.config['UPLOAD_FOLDER']):
    os.makedirs(app.config['UPLOAD_FOLDER'])

# --- MODELS ---

class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(100), nullable=False)
    is_admin = db.Column(db.Boolean, default=False)
    materials = db.relationship('Material', backref='uploader', lazy=True)

class Material(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    filename = db.Column(db.String(100), nullable=False)
    original_filename = db.Column(db.String(255), nullable=False)
    subject = db.Column(db.String(50), nullable=False)
    chapter = db.Column(db.String(100), nullable=True)
    description = db.Column(db.String(200))
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    created_at = db.Column(db.DateTime, default=datetime.utcnow)

class ChatMessage(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    username = db.Column(db.String(50), nullable=False)
    message = db.Column(db.Text, nullable=False)
    timestamp = db.Column(db.DateTime, default=datetime.utcnow)

@login_manager.user_loader
def load_user(user_id):
    return User.query.get(int(user_id))

# --- HELPERS ---

def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash('Access denied: Admins only.')
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorated_function

def cleanup_chat():
    """Deletes chat messages older than 1 hour."""
    one_hour_ago = datetime.utcnow() - timedelta(hours=1)
    ChatMessage.query.filter(ChatMessage.timestamp < one_hour_ago).delete()
    db.session.commit()

# --- ROUTES ---

@app.route('/')
def index():
    cleanup_chat()
    materials = Material.query.all()
    return render_template('index.html', materials=materials)

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        user = User.query.filter_by(username=username).first()
        if user and check_password_hash(user.password, password):
            user.permanent = True
            login_user(user)
            return redirect(url_for('dashboard'))
        flash('Invalid username or password')
    return render_template('login.html')

@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username')
        password = request.form.get('password')
        if User.query.filter_by(username=username).first():
            flash('Username already exists!')
        else:
            new_user = User(username=username, password=generate_password_hash(password))
            db.session.add(new_user)
            db.session.commit()
            flash('Registration successful! Please log in.')
            return redirect(url_for('login'))
    return render_template('register.html')

@app.route('/dashboard')
@login_required
def dashboard():
    user_materials = Material.query.filter_by(user_id=current_user.id).all()
    return render_template('dashboard.html', user_materials=user_materials)

@app.route('/upload', methods=['GET', 'POST'])
@login_required
def upload():
    if request.method == 'POST':
        subject = request.form.get('subject')
        description = request.form.get('description')
        file = request.files.get('file')
        chapter = request.form.get('chapter')

        if not file or file.filename == '':
            flash('No file selected')
            return redirect(url_for('upload'))

        if subject == 'other_subject':
            subject = request.form.get('new_subject')
        
        if chapter == 'other_chapter':
            chapter = request.form.get('new_chapter')

        filename = secure_filename(file.filename)
        file_path = os.path.join(app.config['UPLOAD_FOLDER'], filename)
        file.save(file_path)

        new_material = Material(
            filename=filename,
            original_filename=file.filename,
            subject=subject,
            chapter=chapter,
            description=description,
            user_id=current_user.id
        )
        db.session.add(new_material)
        db.session.commit()
        flash('File uploaded successfully!')
        return redirect(url_for('dashboard'))

    return render_template('upload.html')

@app.route('/download/<int:material_id>')
@login_required
def download(material_id):
    material = Material.query.get_or_404(material_id)
    return send_from_directory(app.config['UPLOAD_FOLDER'], material.filename, as_attachment=True)

@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect(url_for('index'))

# --- CHAT ROUTES ---

@app.route('/chat/send', methods=['POST'])
@login_required
def chat_send():
    message = request.json.get('message')
    if message:
        new_msg = ChatMessage(user_id=current_user.id, username=current_user.username, message=message)
        db.session.add(new_msg)
        db.session.commit()
        cleanup_chat()
        return jsonify({'status': 'success'})
    return jsonify({'status': 'error'}), 400

@app.route('/chat/messages')
def chat_messages():
    cleanup_chat()
    messages = ChatMessage.query.order_by(ChatMessage.timestamp.asc()).all()
    return jsonify([{
        'username': m.username,
        'message': m.message,
        'timestamp': m.timestamp.strftime('%H:%M')
    } for m in messages])

if __name__ == '__main__':
    with app.app_context():
        db.create_all()
        # Admin Initialization
        if not User.query.filter_by(username='Nakul').first():
            admin = User(username='Nakul', password=generate_password_hash('admin123'), is_admin=True)
            db.session.add(admin)
            db.session.commit()
            
    app.run(debug=True, host='0.0.0.0', port=5000)
