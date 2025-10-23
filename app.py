from flask import Flask, request, jsonify, session, render_template, send_from_directory
from flask_sqlalchemy import SQLAlchemy
from werkzeug.utils import secure_filename
from functools import wraps
from datetime import datetime
import os

app = Flask(__name__)
app.config['SECRET_KEY'] = 'hospital-sanitas-secret-key-2025'
app.config['SQLALCHEMY_DATABASE_URI'] = 'postgresql://postgres:admin@localhost:5432/hospital_sanitas'



# Inicialización de Flask
app = Flask(__name__)
app.secret_key = os.environ.get('SECRET_KEY', '1234')

# Configuración de la base de datos
DATABASE_URL = os.environ.get('DATABASE_URL')

if DATABASE_URL:
    # Producción - Render proporciona DATABASE_URL automáticamente
    if DATABASE_URL.startswith('postgresql://'):
        DATABASE_URL = DATABASE_URL.replace('postgresql://', 'postgresql+psycopg://', 1)
    elif DATABASE_URL.startswith('postgres://'):
        DATABASE_URL = DATABASE_URL.replace('postgres://', 'postgresql+psycopg://', 1)
    app.config['SQLALCHEMY_DATABASE_URI'] = DATABASE_URL
else:
    # Desarrollo
    app.config['SQLALCHEMY_DATABASE_URI'] = 'postgresql+psycopg://hospital_user:p3uUDHnQELqMfoeskYDZZUaOVVXQzx1o@dpg-d3t9mui4d50c73d2m8m0-a.oregon-postgres.render.com:5432/hospital_db_adl5'

app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False
app.config['UPLOAD_FOLDER'] = os.path.join(os.path.dirname(__file__), 'static', 'uploads')
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024  # 16MB max

# Extensiones de archivo permitidas
ALLOWED_EXTENSIONS = {'pdf', 'png', 'jpg', 'jpeg', 'gif', 'doc', 'docx', 'dcm', 'dicom'}

db = SQLAlchemy(app)

# Crear carpeta de uploads si no existe
os.makedirs(app.config['UPLOAD_FOLDER'], exist_ok=True)

# ===================== DECORADORES DE SEGURIDAD =====================

def login_required(f):
    """Decorador para rutas que requieren autenticación"""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if 'usuario_id' not in session:
            return jsonify({'success': False, 'message': 'No autorizado'}), 401
        return f(*args, **kwargs)
    return decorated_function

def role_required(*roles):
    """Decorador para rutas que requieren roles específicos"""
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if 'rol' not in session or session['rol'] not in roles:
                return jsonify({'success': False, 'message': 'Acceso denegado'}), 403
            return f(*args, **kwargs)
        return decorated_function
    return decorator

# ===================== FUNCIONES AUXILIARES =====================

def allowed_file(filename):
    """Verifica si el archivo tiene una extensión permitida"""
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

def get_paciente_id_from_user():
    """Obtiene el ID del paciente desde el usuario en sesión"""
    if session.get('rol') == 'paciente':
        cursor = db.session.connection().connection.cursor()
        cursor.execute("SELECT id FROM pacientes WHERE usuario_id = %s", (session['usuario_id'],))
        result = cursor.fetchone()
        return result[0] if result else None
    return None

# ===================== RUTAS DE AUTENTICACIÓN =====================

@app.route('/')
def index():
    """Página principal"""
    return render_template('login.html')

@app.route('/login', methods=['POST'])
def login():
    """Endpoint para iniciar sesión con redirección según rol"""
    try:
        data = request.get_json()
        email = data.get('email')
        contrasena = data.get('contrasena')

        if not email or not contrasena:
            return jsonify({'success': False, 'message': 'Email y contraseña son requeridos'}), 400

        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            SELECT id, email, contrasena, rol, activo
            FROM usuarios 
            WHERE email = %s
        """, (email,))
        
        result = cursor.fetchone()
        if not result:
            return jsonify({'success': False, 'message': 'Usuario no encontrado'}), 404
        
        columns = ['id', 'email', 'contrasena', 'rol', 'activo']
        user_data = dict(zip(columns, result))
        
        if not user_data['activo']:
            return jsonify({'success': False, 'message': 'Usuario inactivo'}), 403
        
        # En producción usar hash (bcrypt), aquí simplificado
        if user_data['contrasena'] == contrasena:
            session['usuario_id'] = user_data['id']
            session['email'] = user_data['email']
            session['rol'] = user_data['rol']

            # Actualizar último acceso
            cursor.execute("""
                UPDATE usuarios SET ultimo_acceso = NOW() WHERE id = %s
            """, (user_data['id'],))
            db.session.commit()

            # Determinar redirección según rol
            if user_data['rol'] == 'administrador':
                redirect_url = '/dashboard-admin'
            elif user_data['rol'] == 'medico':
                redirect_url = '/dashboard-medico'
            else:
                redirect_url = '/dashboard-paciente'

            return jsonify({
                'success': True,
                'message': 'Login exitoso',
                'email': user_data['email'],
                'rol': user_data['rol'],
                'redirect': redirect_url
            })
        else:
            return jsonify({'success': False, 'message': 'Contraseña incorrecta'}), 401

    except Exception as e:
        db.session.rollback()
        print(f"Error en login: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/logout', methods=['POST'])
@login_required
def logout():
    """Cerrar sesión"""
    session.clear()
    return jsonify({'success': True, 'message': 'Sesión cerrada exitosamente'})


@app.route('/register', methods=['GET'])
def register_page():
    """Página de registro"""
    return render_template('registro.html')

@app.route('/register', methods=['POST'])
def register():
    """Registro de nuevo usuario/paciente"""
    try:
        data = request.get_json()
        
        # Validar datos requeridos
        required_fields = ['email', 'contrasena', 'nombres', 'apellidos', 'identificacion', 'fecha_nacimiento']
        for field in required_fields:
            if not data.get(field):
                return jsonify({'success': False, 'message': f'Campo {field} es requerido'}), 400

        cursor = db.session.connection().connection.cursor()
        
        # Verificar si el email ya existe
        cursor.execute("SELECT id FROM usuarios WHERE email = %s", (data['email'],))
        if cursor.fetchone():
            return jsonify({'success': False, 'message': 'El email ya está registrado'}), 400
        
        # Verificar si la identificación ya existe
        cursor.execute("SELECT id FROM pacientes WHERE identificacion = %s", (data['identificacion'],))
        if cursor.fetchone():
            return jsonify({'success': False, 'message': 'La identificación ya está registrada'}), 400

        # Crear usuario
        cursor.execute("""
            INSERT INTO usuarios (email, contrasena, rol, activo, fecha_creacion)
            VALUES (%s, %s, 'paciente', true, NOW())
            RETURNING id
        """, (data['email'], data['contrasena']))
        
        usuario_id = cursor.fetchone()[0]

        # Crear paciente
        cursor.execute("""
            INSERT INTO pacientes (
                usuario_id, nombres, apellidos, identificacion, 
                fecha_nacimiento, genero, telefono, direccion,
                contacto_emergencia_nombre, contacto_emergencia_telefono, 
                contacto_emergencia_relacion
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            RETURNING id
        """, (
            usuario_id,
            data['nombres'],
            data['apellidos'],
            data['identificacion'],
            data['fecha_nacimiento'],
            data.get('genero'),
            data.get('telefono'),
            data.get('direccion'),
            data.get('contacto_emergencia_nombre'),
            data.get('contacto_emergencia_telefono'),
            data.get('contacto_emergencia_relacion')
        ))
        
        paciente_id = cursor.fetchone()[0]
        db.session.commit()

        return jsonify({
            'success': True,
            'message': 'Registro exitoso',
            'usuario_id': usuario_id,
            'paciente_id': paciente_id
        }), 201

    except Exception as e:
        db.session.rollback()
        print(f"Error en registro: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ===================== RUTAS DE PACIENTES =====================

@app.route('/pacientes', methods=['GET'])
@login_required
@role_required('medico', 'administrador')
def get_pacientes():
    """Obtener lista de pacientes (solo médicos y administradores)"""
    try:
        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            SELECT p.id, p.nombres, p.apellidos, p.identificacion, 
                   p.fecha_nacimiento, p.genero, p.telefono, u.email
            FROM pacientes p
            JOIN usuarios u ON p.usuario_id = u.id
            WHERE u.activo = true
            ORDER BY p.apellidos, p.nombres
        """)
        
        columns = ['id', 'nombres', 'apellidos', 'identificacion', 
                   'fecha_nacimiento', 'genero', 'telefono', 'email']
        pacientes = [dict(zip(columns, row)) for row in cursor.fetchall()]
        
        # Convertir fecha a string
        for p in pacientes:
            if p['fecha_nacimiento']:
                p['fecha_nacimiento'] = p['fecha_nacimiento'].isoformat()
        
        return jsonify({'success': True, 'pacientes': pacientes})
    
    except Exception as e:
        print(f"Error al obtener pacientes: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/mi-informacion', methods=['GET'])
@login_required
@role_required('paciente')
def get_mi_informacion():
    """Obtener información del paciente autenticado"""
    try:
        cursor = db.session.connection().connection.cursor()
        
        # Obtener ID del paciente desde el usuario en sesión
        cursor.execute("""
            SELECT p.*, u.email
            FROM pacientes p
            JOIN usuarios u ON p.usuario_id = u.id
            WHERE p.usuario_id = %s
        """, (session['usuario_id'],))
        
        result = cursor.fetchone()
        if not result:
            return jsonify({'success': False, 'message': 'Paciente no encontrado'}), 404
        
        columns = [desc[0] for desc in cursor.description]
        paciente = dict(zip(columns, result))
        
        # Convertir fecha a string
        if paciente['fecha_nacimiento']:
            paciente['fecha_nacimiento'] = paciente['fecha_nacimiento'].isoformat()
        
        return jsonify({'success': True, 'paciente': paciente})
    
    except Exception as e:
        print(f"Error al obtener información del paciente: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/pacientes/<int:paciente_id>', methods=['GET'])
@login_required
def get_paciente(paciente_id):
    """Obtener información detallada de un paciente"""
    try:
        # Verificar permisos
        if session['rol'] == 'paciente':
            # Un paciente solo puede ver su propia información
            mi_paciente_id = get_paciente_id_from_user()
            if paciente_id != mi_paciente_id:
                return jsonify({'success': False, 'message': 'No autorizado'}), 403

        cursor = db.session.connection().connection.cursor()
        
        # Datos básicos del paciente
        cursor.execute("""
            SELECT p.*, u.email
            FROM pacientes p
            JOIN usuarios u ON p.usuario_id = u.id
            WHERE p.id = %s
        """, (paciente_id,))
        
        result = cursor.fetchone()
        if not result:
            return jsonify({'success': False, 'message': 'Paciente no encontrado'}), 404
        
        columns = [desc[0] for desc in cursor.description]
        paciente = dict(zip(columns, result))
        
        # Convertir fecha a string
        if paciente['fecha_nacimiento']:
            paciente['fecha_nacimiento'] = paciente['fecha_nacimiento'].isoformat()
        
        return jsonify({'success': True, 'paciente': paciente})
    
    except Exception as e:
        print(f"Error al obtener paciente: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ===================== RUTAS DE ALERGIAS =====================

@app.route('/pacientes/<int:paciente_id>/alergias', methods=['GET'])
@login_required
def get_alergias(paciente_id):
    """Obtener alergias de un paciente"""
    try:
        # Verificar permisos
        if session['rol'] == 'paciente' and get_paciente_id_from_user() != paciente_id:
            return jsonify({'success': False, 'message': 'No autorizado'}), 403

        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            SELECT id, nombre, tipo, severidad, reaccion, fecha_diagnostico, notas
            FROM alergias
            WHERE paciente_id = %s
            ORDER BY fecha_diagnostico DESC
        """, (paciente_id,))
        
        columns = [desc[0] for desc in cursor.description]
        alergias = [dict(zip(columns, row)) for row in cursor.fetchall()]
        
        # Convertir fechas a string
        for a in alergias:
            if a['fecha_diagnostico']:
                a['fecha_diagnostico'] = a['fecha_diagnostico'].isoformat()
        
        return jsonify({'success': True, 'alergias': alergias})
    
    except Exception as e:
        print(f"Error al obtener alergias: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/pacientes/<int:paciente_id>/alergias', methods=['POST'])
@login_required
@role_required('medico', 'administrador')
def add_alergia(paciente_id):
    """Agregar nueva alergia a un paciente"""
    try:
        data = request.get_json()
        
        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            INSERT INTO alergias (
                paciente_id, nombre, tipo, severidad, reaccion, 
                fecha_diagnostico, notas, fecha_registro
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            RETURNING id
        """, (
            paciente_id,
            data.get('nombre'),
            data.get('tipo'),
            data.get('severidad'),
            data.get('reaccion'),
            data.get('fecha_diagnostico'),
            data.get('notas')
        ))
        
        alergia_id = cursor.fetchone()[0]
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Alergia registrada exitosamente',
            'alergia_id': alergia_id
        }), 201
    
    except Exception as e:
        db.session.rollback()
        print(f"Error al agregar alergia: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ===================== RUTAS DE ENFERMEDADES =====================

@app.route('/pacientes/<int:paciente_id>/enfermedades', methods=['GET'])
@login_required
def get_enfermedades(paciente_id):
    """Obtener enfermedades de un paciente"""
    try:
        if session['rol'] == 'paciente' and get_paciente_id_from_user() != paciente_id:
            return jsonify({'success': False, 'message': 'No autorizado'}), 403

        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            SELECT id, nombre, tipo, fecha_diagnostico, estado, tratamiento, notas
            FROM enfermedades
            WHERE paciente_id = %s
            ORDER BY fecha_diagnostico DESC
        """, (paciente_id,))
        
        columns = [desc[0] for desc in cursor.description]
        enfermedades = [dict(zip(columns, row)) for row in cursor.fetchall()]
        
        for e in enfermedades:
            if e['fecha_diagnostico']:
                e['fecha_diagnostico'] = e['fecha_diagnostico'].isoformat()
        
        return jsonify({'success': True, 'enfermedades': enfermedades})
    
    except Exception as e:
        print(f"Error al obtener enfermedades: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/pacientes/<int:paciente_id>/enfermedades', methods=['POST'])
@login_required
@role_required('medico', 'administrador')
def add_enfermedad(paciente_id):
    """Agregar nueva enfermedad a un paciente"""
    try:
        data = request.get_json()
        
        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            INSERT INTO enfermedades (
                paciente_id, nombre, tipo, fecha_diagnostico, 
                estado, tratamiento, notas, fecha_registro
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            RETURNING id
        """, (
            paciente_id,
            data.get('nombre'),
            data.get('tipo'),
            data.get('fecha_diagnostico'),
            data.get('estado', 'activa'),
            data.get('tratamiento'),
            data.get('notas')
        ))
        
        enfermedad_id = cursor.fetchone()[0]
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Enfermedad registrada exitosamente',
            'enfermedad_id': enfermedad_id
        }), 201
    
    except Exception as e:
        db.session.rollback()
        print(f"Error al agregar enfermedad: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ===================== RUTAS DE CIRUGÍAS =====================

@app.route('/pacientes/<int:paciente_id>/cirugias', methods=['GET'])
@login_required
def get_cirugias(paciente_id):
    """Obtener cirugías de un paciente"""
    try:
        if session['rol'] == 'paciente' and get_paciente_id_from_user() != paciente_id:
            return jsonify({'success': False, 'message': 'No autorizado'}), 403

        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            SELECT id, nombre, fecha_cirugia, hospital, cirujano, 
                   complicaciones, notas
            FROM cirugias
            WHERE paciente_id = %s
            ORDER BY fecha_cirugia DESC
        """, (paciente_id,))
        
        columns = [desc[0] for desc in cursor.description]
        cirugias = [dict(zip(columns, row)) for row in cursor.fetchall()]
        
        for c in cirugias:
            if c['fecha_cirugia']:
                c['fecha_cirugia'] = c['fecha_cirugia'].isoformat()
        
        return jsonify({'success': True, 'cirugias': cirugias})
    
    except Exception as e:
        print(f"Error al obtener cirugías: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/pacientes/<int:paciente_id>/cirugias', methods=['POST'])
@login_required
@role_required('medico', 'administrador')
def add_cirugia(paciente_id):
    """Agregar nueva cirugía a un paciente"""
    try:
        data = request.get_json()
        
        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            INSERT INTO cirugias (
                paciente_id, nombre, fecha_cirugia, hospital, 
                cirujano, complicaciones, notas, fecha_registro
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            RETURNING id
        """, (
            paciente_id,
            data.get('nombre'),
            data.get('fecha_cirugia'),
            data.get('hospital'),
            data.get('cirujano'),
            data.get('complicaciones'),
            data.get('notas')
        ))
        
        cirugia_id = cursor.fetchone()[0]
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Cirugía registrada exitosamente',
            'cirugia_id': cirugia_id
        }), 201
    
    except Exception as e:
        db.session.rollback()
        print(f"Error al agregar cirugía: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ===================== RUTAS DE VACUNAS =====================

@app.route('/pacientes/<int:paciente_id>/vacunas', methods=['GET'])
@login_required
def get_vacunas(paciente_id):
    """Obtener vacunas de un paciente"""
    try:
        if session['rol'] == 'paciente' and get_paciente_id_from_user() != paciente_id:
            return jsonify({'success': False, 'message': 'No autorizado'}), 403

        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            SELECT id, nombre, fecha_aplicacion, dosis, lote, 
                   proxima_dosis, notas
            FROM vacunas
            WHERE paciente_id = %s
            ORDER BY fecha_aplicacion DESC
        """, (paciente_id,))
        
        columns = [desc[0] for desc in cursor.description]
        vacunas = [dict(zip(columns, row)) for row in cursor.fetchall()]
        
        for v in vacunas:
            if v['fecha_aplicacion']:
                v['fecha_aplicacion'] = v['fecha_aplicacion'].isoformat()
            if v['proxima_dosis']:
                v['proxima_dosis'] = v['proxima_dosis'].isoformat()
        
        return jsonify({'success': True, 'vacunas': vacunas})
    
    except Exception as e:
        print(f"Error al obtener vacunas: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/pacientes/<int:paciente_id>/vacunas', methods=['POST'])
@login_required
@role_required('medico', 'administrador')
def add_vacuna(paciente_id):
    """Agregar nueva vacuna a un paciente"""
    try:
        data = request.get_json()
        
        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            INSERT INTO vacunas (
                paciente_id, nombre, fecha_aplicacion, dosis, 
                lote, proxima_dosis, notas, fecha_registro
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            RETURNING id
        """, (
            paciente_id,
            data.get('nombre'),
            data.get('fecha_aplicacion'),
            data.get('dosis'),
            data.get('lote'),
            data.get('proxima_dosis'),
            data.get('notas')
        ))
        
        vacuna_id = cursor.fetchone()[0]
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Vacuna registrada exitosamente',
            'vacuna_id': vacuna_id
        }), 201
    
    except Exception as e:
        db.session.rollback()
        print(f"Error al agregar vacuna: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ===================== RUTAS DE MEDICAMENTOS =====================

@app.route('/pacientes/<int:paciente_id>/medicamentos', methods=['GET'])
@login_required
def get_medicamentos(paciente_id):
    """Obtener medicamentos de un paciente"""
    try:
        if session['rol'] == 'paciente' and get_paciente_id_from_user() != paciente_id:
            return jsonify({'success': False, 'message': 'No autorizado'}), 403

        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            SELECT id, nombre, dosis, frecuencia, via_administracion, 
                   fecha_inicio, fecha_fin, medico_prescriptor, notas
            FROM medicamentos
            WHERE paciente_id = %s
            ORDER BY fecha_inicio DESC
        """, (paciente_id,))
        
        columns = [desc[0] for desc in cursor.description]
        medicamentos = [dict(zip(columns, row)) for row in cursor.fetchall()]
        
        for m in medicamentos:
            if m['fecha_inicio']:
                m['fecha_inicio'] = m['fecha_inicio'].isoformat()
            if m['fecha_fin']:
                m['fecha_fin'] = m['fecha_fin'].isoformat()
        
        return jsonify({'success': True, 'medicamentos': medicamentos})
    
    except Exception as e:
        print(f"Error al obtener medicamentos: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/pacientes/<int:paciente_id>/medicamentos', methods=['POST'])
@login_required
@role_required('medico', 'administrador')
def add_medicamento(paciente_id):
    """Agregar nuevo medicamento a un paciente"""
    try:
        data = request.get_json()
        
        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            INSERT INTO medicamentos (
                paciente_id, nombre, dosis, frecuencia, via_administracion,
                fecha_inicio, fecha_fin, medico_prescriptor, notas, fecha_registro
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            RETURNING id
        """, (
            paciente_id,
            data.get('nombre'),
            data.get('dosis'),
            data.get('frecuencia'),
            data.get('via_administracion'),
            data.get('fecha_inicio'),
            data.get('fecha_fin'),
            data.get('medico_prescriptor'),
            data.get('notas')
        ))
        
        medicamento_id = cursor.fetchone()[0]
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Medicamento registrado exitosamente',
            'medicamento_id': medicamento_id
        }), 201
    
    except Exception as e:
        db.session.rollback()
        print(f"Error al agregar medicamento: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ===================== RUTAS DE HÁBITOS =====================

@app.route('/pacientes/<int:paciente_id>/habitos', methods=['GET'])
@login_required
def get_habitos(paciente_id):
    """Obtener hábitos de salud de un paciente"""
    try:
        if session['rol'] == 'paciente' and get_paciente_id_from_user() != paciente_id:
            return jsonify({'success': False, 'message': 'No autorizado'}), 403

        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            SELECT id, tipo, descripcion, frecuencia, fecha_inicio, 
                   fecha_fin, notas
            FROM habitos
            WHERE paciente_id = %s
            ORDER BY fecha_inicio DESC
        """, (paciente_id,))
        
        columns = [desc[0] for desc in cursor.description]
        habitos = [dict(zip(columns, row)) for row in cursor.fetchall()]
        
        for h in habitos:
            if h['fecha_inicio']:
                h['fecha_inicio'] = h['fecha_inicio'].isoformat()
            if h['fecha_fin']:
                h['fecha_fin'] = h['fecha_fin'].isoformat()
        
        return jsonify({'success': True, 'habitos': habitos})
    
    except Exception as e:
        print(f"Error al obtener hábitos: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/pacientes/<int:paciente_id>/habitos', methods=['POST'])
@login_required
@role_required('medico', 'administrador')
def add_habito(paciente_id):
    """Agregar nuevo hábito de salud a un paciente"""
    try:
        data = request.get_json()
        
        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            INSERT INTO habitos (
                paciente_id, tipo, descripcion, frecuencia,
                fecha_inicio, fecha_fin, notas, fecha_registro
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, NOW())
            RETURNING id
        """, (
            paciente_id,
            data.get('tipo'),
            data.get('descripcion'),
            data.get('frecuencia'),
            data.get('fecha_inicio'),
            data.get('fecha_fin'),
            data.get('notas')
        ))
        
        habito_id = cursor.fetchone()[0]
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Hábito registrado exitosamente',
            'habito_id': habito_id
        }), 201
    
    except Exception as e:
        db.session.rollback()
        print(f"Error al agregar hábito: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ===================== RUTAS DE ANTECEDENTES FAMILIARES =====================

@app.route('/pacientes/<int:paciente_id>/antecedentes-familiares', methods=['GET'])
@login_required
def get_antecedentes_familiares(paciente_id):
    """Obtener antecedentes familiares de un paciente"""
    try:
        if session['rol'] == 'paciente' and get_paciente_id_from_user() != paciente_id:
            return jsonify({'success': False, 'message': 'No autorizado'}), 403

        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            SELECT id, parentesco, enfermedad, edad_diagnostico, 
                   estado, notas
            FROM antecedentes_familiares
            WHERE paciente_id = %s
            ORDER BY parentesco, enfermedad
        """, (paciente_id,))
        
        columns = [desc[0] for desc in cursor.description]
        antecedentes = [dict(zip(columns, row)) for row in cursor.fetchall()]
        
        return jsonify({'success': True, 'antecedentes_familiares': antecedentes})
    
    except Exception as e:
        print(f"Error al obtener antecedentes familiares: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/pacientes/<int:paciente_id>/antecedentes-familiares', methods=['POST'])
@login_required
@role_required('medico', 'administrador')
def add_antecedente_familiar(paciente_id):
    """Agregar nuevo antecedente familiar a un paciente"""
    try:
        data = request.get_json()
        
        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            INSERT INTO antecedentes_familiares (
                paciente_id, parentesco, enfermedad, edad_diagnostico,
                estado, notas, fecha_registro
            ) VALUES (%s, %s, %s, %s, %s, %s, NOW())
            RETURNING id
        """, (
            paciente_id,
            data.get('parentesco'),
            data.get('enfermedad'),
            data.get('edad_diagnostico'),
            data.get('estado'),
            data.get('notas')
        ))
        
        antecedente_id = cursor.fetchone()[0]
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Antecedente familiar registrado exitosamente',
            'antecedente_id': antecedente_id
        }), 201
    
    except Exception as e:
        db.session.rollback()
        print(f"Error al agregar antecedente familiar: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ===================== RUTAS DE ARCHIVOS MÉDICOS =====================

@app.route('/pacientes/<int:paciente_id>/archivos', methods=['GET'])
@login_required
def get_archivos(paciente_id):
    """Obtener archivos médicos de un paciente"""
    try:
        # Validar permisos: los médicos pueden ver todos, los pacientes solo los suyos
        if session['rol'] == 'paciente' and get_paciente_id_from_user() != paciente_id:
            return jsonify({'success': False, 'message': 'No autorizado'}), 403

        cursor = db.session.connection().connection.cursor()
        # Consulta simplificada para evitar errores de JOIN
        cursor.execute("""
            SELECT id, nombre_archivo, tipo_archivo, categoria,
                   descripcion, fecha_subida, tamano_kb
            FROM archivos_medicos
            WHERE paciente_id = %s
            ORDER BY fecha_subida DESC
        """, (paciente_id,))
        
        columns = [desc[0] for desc in cursor.description]
        archivos = [dict(zip(columns, row)) for row in cursor.fetchall()]
        
        # Convertir fechas a string ISO
        for a in archivos:
            if a.get('fecha_subida'):
                a['fecha_subida'] = a['fecha_subida'].isoformat()
        
        return jsonify({'success': True, 'archivos': archivos})
    
    except Exception as e:
        print(f"Error al obtener archivos: {str(e)}")
        import traceback
        traceback.print_exc()  # Esto imprimirá el error completo en la consola
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/pacientes/<int:paciente_id>/archivos', methods=['POST'])
@login_required
@role_required('medico', 'administrador')
def upload_archivo(paciente_id):
    """Subir archivo médico para un paciente"""
    try:
        # Verificar que el paciente existe
        cursor = db.session.connection().connection.cursor()
        cursor.execute("SELECT id FROM pacientes WHERE id = %s", (paciente_id,))
        if not cursor.fetchone():
            return jsonify({'success': False, 'message': 'Paciente no encontrado'}), 404

        # Verificar que se envió un archivo
        if 'archivo' not in request.files:
            return jsonify({'success': False, 'message': 'No se envió ningún archivo'}), 400
        
        file = request.files['archivo']
        
        if file.filename == '':
            return jsonify({'success': False, 'message': 'Nombre de archivo vacío'}), 400
        
        if not allowed_file(file.filename):
            return jsonify({'success': False, 'message': 'Tipo de archivo no permitido'}), 400
        
        # Crear nombre de archivo seguro y único
        filename = secure_filename(file.filename)
        timestamp = datetime.now().strftime('%Y%m%d_%H%M%S')
        unique_filename = f"{paciente_id}_{timestamp}_{filename}"
        filepath = os.path.join(app.config['UPLOAD_FOLDER'], unique_filename)
        
        # Guardar archivo
        file.save(filepath)
        
        # Obtener tamaño del archivo en KB
        file_size_kb = os.path.getsize(filepath) / 1024
        
        # Obtener ID del médico si es médico
        medico_id = None
        if session['rol'] == 'medico':
            cursor.execute("SELECT id FROM medicos WHERE usuario_id = %s", (session['usuario_id'],))
            result = cursor.fetchone()
            medico_id = result[0] if result else None
        
        # Registrar en base de datos
        cursor.execute("""
            INSERT INTO archivos_medicos (
                paciente_id, nombre_archivo, nombre_original, tipo_archivo,
                categoria, descripcion, ruta_archivo, tamano_kb,
                subido_por_medico_id, fecha_subida
            ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, NOW())
            RETURNING id
        """, (
            paciente_id,
            unique_filename,
            filename,
            file.content_type,
            request.form.get('categoria', 'otros'),
            request.form.get('descripcion', ''),
            filepath,
            file_size_kb,
            medico_id
        ))
        
        archivo_id = cursor.fetchone()[0]
        db.session.commit()
        
        return jsonify({
            'success': True,
            'message': 'Archivo subido exitosamente',
            'archivo_id': archivo_id,
            'filename': unique_filename
        }), 201
    
    except Exception as e:
        db.session.rollback()
        print(f"Error al subir archivo: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/archivos/<int:archivo_id>/download', methods=['GET'])
@login_required
def download_archivo(archivo_id):
    """Descargar archivo médico"""
    try:
        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            SELECT a.nombre_archivo, a.ruta_archivo, a.paciente_id
            FROM archivos_medicos a
            WHERE a.id = %s
        """, (archivo_id,))
        
        result = cursor.fetchone()
        if not result:
            return jsonify({'success': False, 'message': 'Archivo no encontrado'}), 404
        
        nombre_archivo, ruta_archivo, paciente_id = result
        
        # Verificar permisos
        if session['rol'] == 'paciente':
            mi_paciente_id = get_paciente_id_from_user()
            if paciente_id != mi_paciente_id:
                return jsonify({'success': False, 'message': 'No autorizado'}), 403
        
        return send_from_directory(
            app.config['UPLOAD_FOLDER'],
            nombre_archivo,
            as_attachment=True
        )
    
    except Exception as e:
        print(f"Error al descargar archivo: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ===================== RUTAS DE HISTORIAL COMPLETO =====================

@app.route('/pacientes/<int:paciente_id>/historial-completo', methods=['GET'])
@login_required
def get_historial_completo(paciente_id):
    """Obtener el historial médico completo de un paciente"""
    try:
        # Verificar permisos
        if session['rol'] == 'paciente' and get_paciente_id_from_user() != paciente_id:
            return jsonify({'success': False, 'message': 'No autorizado'}), 403

        cursor = db.session.connection().connection.cursor()
        
        # Datos del paciente
        cursor.execute("""
            SELECT p.*, u.email
            FROM pacientes p
            JOIN usuarios u ON p.usuario_id = u.id
            WHERE p.id = %s
        """, (paciente_id,))
        
        result = cursor.fetchone()
        if not result:
            return jsonify({'success': False, 'message': 'Paciente no encontrado'}), 404
        
        columns = [desc[0] for desc in cursor.description]
        paciente = dict(zip(columns, result))
        if paciente['fecha_nacimiento']:
            paciente['fecha_nacimiento'] = paciente['fecha_nacimiento'].isoformat()
        
        # Alergias
        cursor.execute("""
            SELECT * FROM alergias WHERE paciente_id = %s ORDER BY fecha_diagnostico DESC
        """, (paciente_id,))
        alergias = [dict(zip([desc[0] for desc in cursor.description], row)) for row in cursor.fetchall()]
        
        # Enfermedades
        cursor.execute("""
            SELECT * FROM enfermedades WHERE paciente_id = %s ORDER BY fecha_diagnostico DESC
        """, (paciente_id,))
        enfermedades = [dict(zip([desc[0] for desc in cursor.description], row)) for row in cursor.fetchall()]
        
        # Cirugías
        cursor.execute("""
            SELECT * FROM cirugias WHERE paciente_id = %s ORDER BY fecha_cirugia DESC
        """, (paciente_id,))
        cirugias = [dict(zip([desc[0] for desc in cursor.description], row)) for row in cursor.fetchall()]
        
        # Vacunas
        cursor.execute("""
            SELECT * FROM vacunas WHERE paciente_id = %s ORDER BY fecha_aplicacion DESC
        """, (paciente_id,))
        vacunas = [dict(zip([desc[0] for desc in cursor.description], row)) for row in cursor.fetchall()]
        
        # Medicamentos
        cursor.execute("""
            SELECT * FROM medicamentos WHERE paciente_id = %s ORDER BY fecha_inicio DESC
        """, (paciente_id,))
        medicamentos = [dict(zip([desc[0] for desc in cursor.description], row)) for row in cursor.fetchall()]
        
        # Hábitos
        cursor.execute("""
            SELECT * FROM habitos WHERE paciente_id = %s ORDER BY fecha_inicio DESC
        """, (paciente_id,))
        habitos = [dict(zip([desc[0] for desc in cursor.description], row)) for row in cursor.fetchall()]
        
        # Antecedentes familiares
        cursor.execute("""
            SELECT * FROM antecedentes_familiares WHERE paciente_id = %s
        """, (paciente_id,))
        antecedentes_familiares = [dict(zip([desc[0] for desc in cursor.description], row)) for row in cursor.fetchall()]
        
        # Archivos
        cursor.execute("""
            SELECT id, nombre_archivo, tipo_archivo, categoria, descripcion, 
                   fecha_subida, tamano_kb
            FROM archivos_medicos WHERE paciente_id = %s ORDER BY fecha_subida DESC
        """, (paciente_id,))
        archivos = [dict(zip([desc[0] for desc in cursor.description], row)) for row in cursor.fetchall()]
        
        # Construir historial completo
        historial_completo = {
            'paciente': paciente,
            'alergias': alergias,
            'enfermedades': enfermedades,
            'cirugias': cirugias,
            'vacunas': vacunas,
            'medicamentos': medicamentos,
            'habitos': habitos,
            'antecedentes_familiares': antecedentes_familiares,
            'archivos': archivos
        }
        
        return jsonify({'success': True, 'historial': historial_completo})
    
    except Exception as e:
        print(f"Error al obtener historial completo: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ===================== RUTAS DE MÉDICOS =====================

@app.route('/medicos', methods=['GET'])
@login_required
@role_required('administrador')
def get_medicos():
    """Obtener lista de médicos (solo administradores)"""
    try:
        cursor = db.session.connection().connection.cursor()
        cursor.execute("""
            SELECT m.id, m.nombres, m.apellidos, m.especialidad, 
                   m.licencia_medica, m.telefono, u.email
            FROM medicos m
            JOIN usuarios u ON m.usuario_id = u.id
            WHERE u.activo = true
            ORDER BY m.apellidos, m.nombres
        """)
        
        columns = ['id', 'nombres', 'apellidos', 'especialidad', 
                   'licencia_medica', 'telefono', 'email']
        medicos = [dict(zip(columns, row)) for row in cursor.fetchall()]
        
        return jsonify({'success': True, 'medicos': medicos})
    
    except Exception as e:
        print(f"Error al obtener médicos: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

@app.route('/register-medico', methods=['POST'])
@login_required
@role_required('administrador')
def register_medico():
    """Registrar nuevo médico (solo administradores)"""
    try:
        data = request.get_json()
        
        # Validar datos requeridos
        required_fields = ['email', 'contrasena', 'nombres', 'apellidos', 'especialidad', 'licencia_medica']
        for field in required_fields:
            if not data.get(field):
                return jsonify({'success': False, 'message': f'Campo {field} es requerido'}), 400

        cursor = db.session.connection().connection.cursor()
        
        # Verificar si el email ya existe
        cursor.execute("SELECT id FROM usuarios WHERE email = %s", (data['email'],))
        if cursor.fetchone():
            return jsonify({'success': False, 'message': 'El email ya está registrado'}), 400

        # Crear usuario
        cursor.execute("""
            INSERT INTO usuarios (email, contrasena, rol, activo, fecha_creacion)
            VALUES (%s, %s, 'medico', true, NOW())
            RETURNING id
        """, (data['email'], data['contrasena']))
        
        usuario_id = cursor.fetchone()[0]

        # Crear médico
        cursor.execute("""
            INSERT INTO medicos (
                usuario_id, nombres, apellidos, especialidad, 
                licencia_medica, telefono
            ) VALUES (%s, %s, %s, %s, %s, %s)
            RETURNING id
        """, (
            usuario_id,
            data['nombres'],
            data['apellidos'],
            data['especialidad'],
            data['licencia_medica'],
            data.get('telefono')
        ))
        
        medico_id = cursor.fetchone()[0]
        db.session.commit()

        return jsonify({
            'success': True,
            'message': 'Médico registrado exitosamente',
            'usuario_id': usuario_id,
            'medico_id': medico_id
        }), 201

    except Exception as e:
        db.session.rollback()
        print(f"Error en registro de médico: {str(e)}")
        return jsonify({'success': False, 'message': str(e)}), 500

# ===================== RUTAS DE VISTAS HTML =====================

@app.route('/dashboard-paciente')
@login_required
@role_required('paciente')
def dashboard_paciente():
    """Dashboard para pacientes"""
    return render_template('dashboard_paciente.html')

@app.route('/dashboard-medico')
@login_required
@role_required('medico')
def dashboard_medico():
    """Dashboard para médicos"""
    return render_template('dashboard_medico.html')

@app.route('/dashboard-admin')
@login_required
@role_required('administrador')
def dashboard_admin():
    """Dashboard para administradores"""
    return render_template('dashboard_admin.html')

# ===================== MAIN =====================

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5050))
    print("Iniciando aplicación Flask...")
    print(f"Servidor corriendo en puerto {port}")
    app.run(host='0.0.0.0', port=port, debug=False)