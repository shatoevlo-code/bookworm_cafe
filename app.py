import os
import time
from datetime import datetime, timedelta
from functools import wraps
from flask import Flask, render_template, redirect, url_for, request, flash, session
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager, UserMixin, login_user, login_required, logout_user, current_user
from werkzeug.security import generate_password_hash, check_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.config['SECRET_KEY'] = os.environ.get('SECRET_KEY', 'college-project-secret-key-2026')
app.config['MAX_CONTENT_LENGTH'] = 5 * 1024 * 1024  # Лимит 5 МБ на загрузку фото

UPLOAD_FOLDER = os.path.join(app.root_path, 'static', 'uploads')
ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'webp'}
ALLOWED_STATUSES = {'Processing', 'Preparing', 'Ready', 'Completed', 'Cancelled'}

app.config['UPLOAD_FOLDER'] = UPLOAD_FOLDER
os.makedirs(UPLOAD_FOLDER, exist_ok=True)


app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///cafe.db'
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

db = SQLAlchemy(app)
login_manager = LoginManager(app)
login_manager.login_view = 'login'
login_manager.login_message = 'Please sign in to continue.'
login_manager.login_message_category = 'warning'


class User(UserMixin, db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), unique=True, nullable=False)
    password = db.Column(db.String(200), nullable=False)
    is_admin = db.Column(db.Boolean, default=False)
    orders = db.relationship('Order', backref='customer', lazy=True)


class Product(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(100), nullable=False)
    category = db.Column(db.String(50), nullable=False)
    description = db.Column(db.String(250), nullable=False)
    price = db.Column(db.Float, nullable=False)
    image_file = db.Column(db.String(150), nullable=True)


class Order(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(db.Integer, db.ForeignKey('user.id'), nullable=False)
    items_summary = db.Column(db.String(500), nullable=False)
    total_price = db.Column(db.Float, nullable=False)
    order_type = db.Column(db.String(50), nullable=False)
    table_number = db.Column(db.String(20), nullable=True)
    status = db.Column(db.String(30), default='Processing')
    created_at = db.Column(db.DateTime, default=datetime.utcnow)


class BookRental(db.Model):
    __tablename__ = 'book_rentals'

    id = db.Column(db.Integer, primary_key=True)

    user_id = db.Column(
        db.Integer,
        db.ForeignKey('user.id'),
        nullable=False
    )

    product_id = db.Column(
        db.Integer,
        db.ForeignKey('product.id'),
        nullable=False
    )

    borrowed_at = db.Column(
        db.DateTime,
        nullable=False,
        default=datetime.utcnow
    )

    due_date = db.Column(
        db.DateTime,
        nullable=False
    )

    returned_at = db.Column(
        db.DateTime,
        nullable=True
    )

    fee_paid = db.Column(
        db.Float,
        nullable=False
    )

    status = db.Column(
        db.String(30),
        nullable=False,
        default='Active'
    )

    user = db.relationship('User', backref='book_rentals')
    product = db.relationship('Product', backref='rentals')

@login_manager.user_loader
def load_user(user_id):
    return db.session.get(User, int(user_id))


def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


def admin_required(f):
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or not current_user.is_admin:
            flash('Access denied. Administrator rights required.', 'danger')
            return redirect(url_for('index'))
        return f(*args, **kwargs)
    return decorated_function


@app.context_processor
def inject_cart_count():
    cart = session.get('cart', {})
    return dict(cart_count=sum(cart.values()))


@app.route('/')
def index():
    category = request.args.get('category')
    search = request.args.get('q', '').strip()
    
    query = Product.query
    if category:
        query = query.filter_by(category=category)
    if search:
        query = query.filter(Product.title.ilike(f'%{search}%'))
        
    products = query.all()
    return render_template('index.html', products=products, active_category=category, search_query=search)


@app.route('/library')
def library():
    books = Product.query.filter_by(category='Books').all()
    return render_template('library.html', products=books)


@app.route('/cafe')
def cafe():
    menu = Product.query.filter(
        Product.category.in_(['Drinks', 'Desserts'])
    ).all()
    return render_template('cafe.html', products=menu)



@app.route('/borrow/<int:product_id>', methods=['POST'])
@login_required
def borrow_book(product_id):
    book = db.session.get(Product, product_id)

    if not book or book.category != 'Books':
        flash('Book not found.', 'danger')
        return redirect(url_for('library'))

    active_rental = BookRental.query.filter_by(
        product_id=book.id,
        status='Active'
    ).first()

    if active_rental:
        flash('Sorry, this book is currently borrowed.', 'warning')
        return redirect(url_for('library'))

    rental_fee = round(book.price * 0.5, 2)
    return_date = datetime.utcnow() + timedelta(days=21)

    rental = BookRental(
        user_id=current_user.id,
        product_id=book.id,
        borrowed_at=datetime.utcnow(),
        due_date=return_date,
        fee_paid=rental_fee,
        status='Active'
    )

    db.session.add(rental)
    db.session.commit()

    flash(
        f'You borrowed "{book.title}" for 21 days! '
        f'Rental fee: ${rental_fee:.2f}. '
        f'Return by: {return_date.strftime("%d %B %Y")}.',
        'success'
    )

    return redirect(url_for('library'))


@app.route('/return_book/<int:rental_id>', methods=['POST'])
@login_required
def return_book(rental_id):
    rental = BookRental.query.filter_by(
        id=rental_id,
        user_id=current_user.id,
        status='Active'
    ).first_or_404()

    rental.status = 'Returned'
    rental.returned_at = datetime.utcnow()

    db.session.commit()

    flash(
        f'"{rental.product.title}" has been returned. Thank you!',
        'success'
    )

    return redirect(url_for('profile'))


@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')

        if len(username) < 3 or len(password) < 4:
            flash('Username must be at least 3 chars and password 4 chars.', 'danger')
            return redirect(url_for('register'))

        if User.query.filter_by(username=username).first():
            flash('Username already exists!', 'danger')
            return redirect(url_for('register'))

        new_user = User(username=username, password=generate_password_hash(password))
        db.session.add(new_user)
        db.session.commit()

        flash('Registration successful! You can now log in.', 'success')
        return redirect(url_for('login'))
    return render_template('register.html')


@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        username = request.form.get('username', '').strip()
        password = request.form.get('password', '')
        user = User.query.filter_by(username=username).first()

        if user and check_password_hash(user.password, password):
            login_user(user)
            return redirect(url_for('admin_panel' if user.is_admin else 'index'))
        flash('Wrong password or login.', 'danger')
    return render_template('login.html')


@app.route('/logout')
@login_required
def logout():
    logout_user()
    flash('You logged out.', 'info')
    return redirect(url_for('index'))


@app.route('/add_to_cart/<int:product_id>', methods=['POST'])
def add_to_cart(product_id):
    product = db.session.get(Product, product_id)
    if product:
        cart = session.get('cart', {})
        pid = str(product_id)
        cart[pid] = cart.get(pid, 0) + 1
        session['cart'] = cart
        flash(f'Added "{product.title}" to your cart!', 'success')
    return redirect(request.referrer or url_for('index'))


@app.route('/cart')
def view_cart():
    cart = session.get('cart', {})
    cart_items = []
    total = 0.0

    for pid, qty in list(cart.items()):
        product = db.session.get(Product, int(pid))
        if product:
            subtotal = round(product.price * qty, 2)
            total = round(total + subtotal, 2)
            cart_items.append({'product': product, 'quantity': qty, 'subtotal': subtotal})
        else:
            cart.pop(pid, None)
            session['cart'] = cart

    return render_template('cart.html', cart_items=cart_items, total=total)


@app.route('/update_cart/<int:product_id>/<action>', methods=['POST'])
def update_cart(product_id, action):
    cart = session.get('cart', {})
    pid = str(product_id)

    if pid in cart:
        if action == 'increase':
            cart[pid] += 1
        elif action == 'decrease':
            cart[pid] -= 1
            if cart[pid] <= 0:
                cart.pop(pid)
        elif action == 'remove':
            cart.pop(pid)

    session['cart'] = cart
    return redirect(url_for('view_cart'))


@app.route('/checkout', methods=['POST'])
@login_required
def checkout():
    cart = session.get('cart', {})
    if not cart:
        flash('Your cart is empty!', 'warning')
        return redirect(url_for('index'))

    order_type = request.form.get('order_type', 'Stay & Read in Café')
    table_number = request.form.get('table_number', '').strip()

    if order_type == 'Takeaway':
        table_number = None
    elif not table_number:
        table_number = 'Any free table'

    items_list = []
    total_price = 0.0

    for pid, qty in cart.items():
        product = db.session.get(Product, int(pid))
        if product:
            items_list.append(f"{product.title} (x{qty})")
            total_price = round(total_price + product.price * qty, 2)

    if not items_list:
        flash('No valid items in cart.', 'danger')
        return redirect(url_for('index'))

    new_order = Order(
        user_id=current_user.id,
        items_summary=', '.join(items_list),
        total_price=total_price,
        order_type=order_type,
        table_number=table_number
    )
    db.session.add(new_order)
    db.session.commit()

    session['cart'] = {}
    flash('Your order has been placed! Enjoy your coffee & reading.', 'success')
    return redirect(url_for('profile'))



@app.route('/profile')
@login_required
def profile():
    user_orders = Order.query.filter_by(
        user_id=current_user.id
    ).order_by(Order.id.desc()).all()

    user_rentals = BookRental.query.filter_by(
        user_id=current_user.id
    ).order_by(BookRental.borrowed_at.desc()).all()

    for rental in user_rentals:
        if rental.status == 'Active' and rental.due_date < datetime.utcnow():
            rental.status = 'Overdue'

    db.session.commit()

    total_spent = round(
        sum(order.total_price for order in user_orders), 2
    )

    return render_template(
        'profile.html',
        orders=user_orders,
        total_spent=total_spent,
        rentals=user_rentals
    )


@app.route('/admin')
@login_required
@admin_required
def admin_panel():
    products = Product.query.order_by(Product.id.desc()).all()
    orders = Order.query.order_by(Order.id.desc()).all()
    total_revenue = round(sum(o.total_price for o in orders if o.status != 'Cancelled'), 2)
    return render_template('admin.html', products=products, orders=orders, total_revenue=total_revenue)


@app.route('/admin/add_product', methods=['POST'])
@login_required
@admin_required
def admin_add_product():
    title = request.form.get('title', '').strip()
    category = request.form.get('category', '').strip()
    description = request.form.get('description', '').strip()
    
    try:
        price = float(request.form.get('price', 0))
        if price <= 0:
            raise ValueError
    except ValueError:
        flash('Price must be a valid number greater than 0.', 'danger')
        return redirect(url_for('admin_panel'))

    image_filename = None
    file = request.files.get('image')

    if file and file.filename:
        if allowed_file(file.filename):
            safe_name = secure_filename(file.filename)
            image_filename = f"uploads/{time.time_ns()}_{safe_name}"

            file.save(
                os.path.join(app.root_path, 'static', image_filename)
        )
        else:
            flash('Invalid image format!', 'danger')
            return redirect(url_for('admin_panel'))

    if file and file.filename != '':
        if allowed_file(file.filename):
            safe_name = secure_filename(file.filename)
            image_filename = f"{time.time_ns()}_{safe_name}"

            file.save(
                os.path.join(app.config['UPLOAD_FOLDER'], image_filename)
)
        else:
            flash('Invalid image format! Use PNG, JPG, JPEG, GIF, or WEBP.', 'danger')
            return redirect(url_for('admin_panel'))

    new_product = Product(
        title=title,
        category=category,
        description=description,
        price=round(price, 2),
    image_file=image_filename
)
    db.session.add(new_product)
    db.session.commit()
    flash(f'Product "{title}" added to catalog!', 'success')
    return redirect(url_for('admin_panel'))
@app.route('/admin/delete_product/<int:product_id>', methods=['POST'])
@login_required
@admin_required
def admin_delete_product(product_id):
    product = db.session.get(Product, product_id)
    if product:
        if product.image_file and product.image_file.startswith('uploads/'):
           img_path = os.path.join(
               app.root_path,
               'static',
                product.image_file
    )

    if os.path.exists(img_path):
        os.remove(img_path)

        db.session.delete(product)
        db.session.commit()
        flash('Product deleted.', 'info')
    return redirect(url_for('admin_panel'))

@app.route('/admin/update_order/<int:order_id>', methods=['POST'])
@login_required
@admin_required
def admin_update_order(order_id):
    order = db.session.get(Order, order_id)
    if order:
        new_status = request.form.get('status')
        if new_status in ALLOWED_STATUSES:
            order.status = new_status
        db.session.commit()
        flash(f'Order #{order.id} status updated to "{new_status}".', 'success')
    else:
        flash('Invalid order status.', 'danger')
    return redirect(url_for('admin_panel'))
def seed_database():
    if not User.query.filter_by(username='admin').first():
        admin_user = User(
            username='admin',
            password=generate_password_hash('admin123'),
            is_admin=True
        )
        db.session.add(admin_user)
        db.session.commit()

    if Product.query.count() == 0:
        initial_items = [
            Product(title='Lavender Raf Coffee', category='Drinks', description='Silky espresso drink with steamed cream and aromatic mountain lavender syrup (300 ml).', price=4.50, image_file='lavand.jpg'),
            Product(title='Classic Cappuccino', category='Drinks', description='Rich 100% Arabica espresso topped with velvety micro-foamed milk.', price=3.80, image_file='cappuccino.jpg'),
            Product(title='Sea Buckthorn & Honey Tea', category='Drinks', description='Warming herbal infusion with sea buckthorn berries, orange slices, and wildflower honey.', price=4.20, image_file='seabuchthorn.jpg'),
            Product(title='Spiced Carrot Cake', category='Desserts', description='Moist walnut and cinnamon sponge layered with smooth cream cheese frosting.', price=5.00, image_file='carrotcake.jpg'),
            Product(title='Almond Croissant', category='Desserts', description='Flaky French butter pastry filled with rich almond frangipane cream.', price=4.00, image_file='almond croissant.jpg'),
            Product(title='M. Bulgakov — "The Master and Margarita"', category='Books', description='Hardcover edition of the timeless literary classic, perfect for a quiet afternoon.', price=14.99, image_file='master and margarita.jpg'),
            Product(title='R. Bradbury — "Fahrenheit 451"', category='Books', description='Iconic dystopian novel exploring a future where books are outlawed.', price=12.50, image_file='fahrenheit.jpg'),
            Product(title='A. de Saint-Exupéry — "The Little Prince"', category='Books', description='Poetic philosophical tale accompanied by the author’s original watercolor illustrations.', price=11.00, image_file='the little prince.jpg'),
        ]
        db.session.bulk_save_objects(initial_items)
        db.session.commit()


with app.app_context():
    db.create_all()
    seed_database()

if __name__ == '__main__':
    app.run(debug=True)
