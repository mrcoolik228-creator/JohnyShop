import os
import json
import uuid
import pyodbc
from datetime import datetime
from flask import Flask, render_template, request, redirect, url_for, session, flash
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = 'johhnyshop_super_secret_key_123'

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.path.join(BASE_DIR, "JohnyShop.accdb")
MSG_PATH = os.path.join(BASE_DIR, "messages.json")


def get_db_connection():
    return pyodbc.connect(
        r"DRIVER={Microsoft Access Driver (*.mdb, *.accdb)};"
        rf"DBQ={DB_PATH};"
    )


# --- ВСПОМОГАТЕЛЬНЫЕ ФУНКЦИИ ДЛЯ ЧАТА ---
def load_messages():
    if not os.path.exists(MSG_PATH):
        return []
    with open(MSG_PATH, 'r', encoding='utf-8') as f:
        try:
            return json.load(f)
        except:
            return []


def save_messages(messages):
    with open(MSG_PATH, 'w', encoding='utf-8') as f:
        json.dump(messages, f, ensure_ascii=False, indent=4)


@app.context_processor
def inject_user():
    return dict(current_user=session.get('user_name'))


# --- ГЛАВНАЯ СТРАНИЦА ---
@app.route('/')
def index():
    filter_anime = request.args.get('anime', '')
    filter_type = request.args.get('type', '')
    min_price = request.args.get('min_price', '')
    max_price = request.args.get('max_price', '')

    conn = get_db_connection()
    cursor = conn.cursor()

    sql = "SELECT ID_Товара, Название, ТипМерча, АнимеТайтл, Цена, ОстатокНаСкладе, Картинка FROM Товар WHERE 1=1"
    params = []

    if filter_anime:
        sql += " AND АнимеТайтл = ?"
        params.append(filter_anime)
    if filter_type:
        sql += " AND ТипМерча = ?"
        params.append(filter_type)
    if min_price:
        sql += " AND Цена >= ?"
        params.append(float(min_price))
    if max_price:
        sql += " AND Цена <= ?"
        params.append(float(max_price))

    rows = cursor.execute(sql, params).fetchall()
    all_anime = cursor.execute("SELECT DISTINCT АнимеТайтл FROM Товар").fetchall()
    all_types = cursor.execute("SELECT DISTINCT ТипМерча FROM Товар").fetchall()
    conn.close()

    # Получаем текущую корзину из сессии
    cart = session.get('cart', {})

    products = []
    for row in rows:
        pid = str(row[0])
        products.append({
            'id': row[0],
            'name': row[1],
            'type': row[2],
            'anime': row[3],
            'price': float(row[4]),
            'stock': row[5],
            'image': row[6] if row[6] else 'no-image.png',
            'in_cart': cart.get(pid, 0)  # Сколько штук уже в корзине
        })

    chat_messages = load_messages()

    return render_template('index.html',
                           products=products,
                           chat_messages=chat_messages,
                           all_anime=[a[0] for a in all_anime],
                           all_types=[t[0] for t in all_types],
                           filter_anime=filter_anime,
                           filter_type=filter_type,
                           min_price=min_price,
                           max_price=max_price)


# --- АВТОРИЗАЦИЯ ---
@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        email = request.form['email']
        password = request.form['password']

        # 1. ПРОВЕРКА ДЛЯ АДМИНИСТРАТОРА
        if email == 'admin' and password == 'admin':
            session['is_admin'] = True
            session['user_name'] = 'Администратор'
            flash('Вы успешно вошли как Администратор!', 'success')
            return redirect(url_for('admin_panel'))

        # 2. ПРОВЕРКА ДЛЯ КЛИЕНТА
        conn = get_db_connection()
        cursor = conn.cursor()
        row = cursor.execute("SELECT ID_Клиента, ФИО, Пароль FROM Клиент WHERE Email = ?", (email,)).fetchone()
        conn.close()

        if row and row[2] and check_password_hash(row[2], password):
            session['user_id'] = row[0]
            session['user_name'] = row[1]
            flash('Вы успешно вошли!', 'success')
            return redirect(url_for('index'))
        else:
            flash('Неверный email или пароль', 'error')

    return render_template('login.html')


@app.route('/logout')
def logout():
    session.clear()
    flash('Вы вышли из аккаунта', 'info')
    return redirect(url_for('index'))


# --- РЕГИСТРАЦИЯ ---
@app.route('/register', methods=['GET', 'POST'])
def register():
    if request.method == 'POST':
        name = request.form['name']
        phone = request.form['phone']
        email = request.form['email']
        password = request.form['password']

        conn = get_db_connection()
        cursor = conn.cursor()

        existing_user = cursor.execute("SELECT ID_Клиента FROM Клиент WHERE Email = ?", (email,)).fetchone()

        if existing_user:
            flash('Пользователь с таким Email уже существует!', 'error')
            conn.close()
            return redirect(url_for('register'))

        hashed_password = generate_password_hash(password)

        try:
            cursor.execute(
                "INSERT INTO Клиент (ФИО, Телефон, Email, Пароль) VALUES (?, ?, ?, ?)",
                (name, phone, email, hashed_password)
            )
            conn.commit()
            flash('Регистрация прошла успешно! Теперь вы можете войти.', 'success')
            return redirect(url_for('login'))
        except Exception as e:
            conn.rollback()
            flash(f'Ошибка при регистрации: {e}', 'error')
        finally:
            conn.close()

    return render_template('register.html')


# --- КОРЗИНА ---
@app.route('/add_to_cart/<int:product_id>')
def add_to_cart(product_id):
    if 'cart' not in session:
        session['cart'] = {}

    cart = dict(session['cart'])
    product_id_str = str(product_id)

    if product_id_str in cart:
        cart[product_id_str] += 1
    else:
        cart[product_id_str] = 1

    session['cart'] = cart
    flash('Товар добавлен в корзину!', 'success')
    return redirect(url_for('index'))


@app.route('/cart')
def cart():
    cart_items = []
    total_price = 0

    if 'cart' in session and session['cart']:
        conn = get_db_connection()
        cursor = conn.cursor()

        for product_id, quantity in session['cart'].items():
            row = cursor.execute("SELECT ID_Товара, Название, Цена FROM Товар WHERE ID_Товара = ?",
                                 (int(product_id),)).fetchone()
            if row:
                item_total = float(row[2]) * quantity
                total_price += item_total
                cart_items.append({
                    'id': row[0],
                    'name': row[1],
                    'price': float(row[2]),
                    'quantity': quantity,
                    'total': item_total
                })
        conn.close()

    return render_template('cart.html', cart_items=cart_items, total_price=total_price)


@app.route('/remove_from_cart/<int:product_id>')
def remove_from_cart(product_id):
    if 'cart' in session:
        cart = dict(session['cart'])
        if str(product_id) in cart:
            del cart[str(product_id)]
            session['cart'] = cart
            flash('Товар удален из корзины', 'info')
    return redirect(url_for('cart'))


@app.route('/checkout', methods=['POST'])
def checkout():
    if 'user_id' not in session:
        flash('Для оформления заказа необходимо войти в аккаунт!', 'error')
        return redirect(url_for('login'))

    cart = session.get('cart', {})
    if not cart:
        flash('Ваша корзина пуста!', 'error')
        return redirect(url_for('cart'))

    address = request.form.get('address')

    conn = get_db_connection()
    cursor = conn.cursor()

    try:
        cursor.execute(
            "INSERT INTO Заказ (ID_Клиента, ДатаЗаказа, Статус, АдресДоставки) VALUES (?, NOW(), ?, ?)",
            (session['user_id'], "Ожидает оплаты", address)
        )

        cursor.execute("SELECT @@IDENTITY")
        order_id = cursor.fetchone()[0]

        for product_id, quantity in cart.items():
            price_row = cursor.execute("SELECT Цена FROM Товар WHERE ID_Товара = ?", (int(product_id),)).fetchone()
            current_price = price_row[0]

            cursor.execute(
                "INSERT INTO ПозицияЗаказа (ID_Заказа, ID_Товара, Количество, ЦенаПродажи) VALUES (?, ?, ?, ?)",
                (order_id, int(product_id), quantity, current_price)
            )

        conn.commit()
        session.pop('cart', None)
        flash(f'Заказ №{order_id} успешно оформлен!', 'success')
        return redirect(url_for('index'))

    except Exception as e:
        conn.rollback()
        flash(f'Ошибка при оформлении заказа: {e}', 'error')
        return redirect(url_for('cart'))
    finally:
        conn.close()


# --- ЛИЧНЫЙ КАБИНЕТ ---
@app.route('/profile')
def profile():
    if 'user_id' not in session:
        flash('Для просмотра профиля необходимо войти в аккаунт!', 'error')
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor()

    user_info = cursor.execute(
        "SELECT ФИО, Телефон, Email FROM Клиент WHERE ID_Клиента = ?",
        (session['user_id'],)
    ).fetchone()

    orders_rows = cursor.execute(
        "SELECT ID_Заказа, ДатаЗаказа, Статус, АдресДоставки FROM Заказ WHERE ID_Клиента = ? ORDER BY ID_Заказа DESC",
        (session['user_id'],)
    ).fetchall()

    orders_list = []
    for order in orders_rows:
        order_id = order[0]

        items_rows = cursor.execute(
            """SELECT ПозицияЗаказа.Количество, ПозицияЗаказа.ЦенаПродажи, Товар.Название 
               FROM ПозицияЗаказа 
               INNER JOIN Товар ON ПозицияЗаказа.ID_Товара = Товар.ID_Товара 
               WHERE ПозицияЗаказа.ID_Заказа = ?""",
            (order_id,)
        ).fetchall()

        items = []
        order_total = 0
        for item in items_rows:
            qty = item[0]
            price = float(item[1])
            name = item[2]
            total = qty * price
            order_total += total
            items.append({'name': name, 'qty': qty, 'price': price, 'total': total})

        orders_list.append({
            'id': order_id,
            'date': order[1],
            'status': order[2],
            'address': order[3],
            'products': items,
            'total': order_total
        })

    conn.close()
    return render_template('profile.html', user_info=user_info, orders=orders_list)


# --- АДМИН-ПАНЕЛЬ (ЗАКАЗЫ) ---
@app.route('/admin')
def admin_panel():
    if not session.get('is_admin'):
        return redirect(url_for('login'))

    current_status = request.args.get('status', 'Все')

    conn = get_db_connection()
    cursor = conn.cursor()

    sql = """SELECT Заказ.ID_Заказа, Клиент.ФИО, Заказ.ДатаЗаказа, Заказ.Статус, Заказ.АдресДоставки 
             FROM Заказ 
             INNER JOIN Клиент ON Заказ.ID_Клиента = Клиент.ID_Клиента"""

    if current_status != 'Все':
        sql += " WHERE Заказ.Статус = ?"
        sql += " ORDER BY Заказ.ID_Заказа DESC"
        orders_rows = cursor.execute(sql, (current_status,)).fetchall()
    else:
        sql += " ORDER BY Заказ.ID_Заказа DESC"
        orders_rows = cursor.execute(sql).fetchall()

    orders = []
    for row in orders_rows:
        orders.append({
            'id': row[0],
            'client_name': row[1],
            'date': row[2],
            'status': row[3],
            'address': row[4]
        })

    conn.close()
    return render_template('admin.html', orders=orders, current_status=current_status)


@app.route('/admin/update_status/<int:order_id>', methods=['POST'])
def update_status(order_id):
    if not session.get('is_admin'):
        return redirect(url_for('login'))

    new_status = request.form.get('status')
    current_tab = request.form.get('current_tab', 'Все')

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("UPDATE Заказ SET Статус = ? WHERE ID_Заказа = ?", (new_status, order_id))
        conn.commit()
        flash(f'Статус заказа №{order_id} успешно изменен на "{new_status}"!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Ошибка при обновлении статуса: {e}', 'error')
    finally:
        conn.close()

    if current_tab == 'Все':
        return redirect(url_for('admin_panel'))
    else:
        return redirect(url_for('admin_panel', status=current_tab))


# --- УПРАВЛЕНИЕ ТОВАРАМИ (АДМИН) ---
@app.route('/admin/products')
def admin_products():
    if not session.get('is_admin'):
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor()
    rows = cursor.execute(
        "SELECT ID_Товара, Название, ТипМерча, АнимеТайтл, Цена, ОстатокНаСкладе, Картинка FROM Товар ORDER BY ID_Товара DESC").fetchall()
    conn.close()

    products = []
    for row in rows:
        products.append({
            'id': row[0],
            'name': row[1],
            'type': row[2],
            'anime': row[3],
            'price': float(row[4]),
            'stock': row[5],
            'image': row[6] if row[6] else 'no-image.png'
        })
    return render_template('admin_products.html', products=products)


@app.route('/admin/add_product', methods=['POST'])
def add_product():
    if not session.get('is_admin'):
        return redirect(url_for('login'))

    name = request.form['name']
    p_type = request.form['type']
    anime = request.form['anime']
    price = float(request.form['price'])
    stock = int(request.form['stock'])

    image_filename = 'no-image.png'
    file = request.files.get('image')
    if file and file.filename != '':
        ext = file.filename.rsplit('.', 1)[1].lower()
        image_filename = f"{uuid.uuid4().hex}.{ext}"
        file.save(os.path.join(BASE_DIR, 'static', 'images', image_filename))

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO Товар (Название, ТипМерча, АнимеТайтл, Цена, ОстатокНаСкладе, Картинка) VALUES (?, ?, ?, ?, ?, ?)",
            (name, p_type, anime, price, stock, image_filename)
        )
        conn.commit()
        flash('Товар успешно добавлен!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Ошибка при добавлении: {e}', 'error')
    finally:
        conn.close()

    return redirect(url_for('admin_products'))


@app.route('/admin/edit_product/<int:product_id>', methods=['GET', 'POST'])
def edit_product(product_id):
    if not session.get('is_admin'):
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor()

    if request.method == 'POST':
        name = request.form['name']
        p_type = request.form['type']
        anime = request.form['anime']
        price = float(request.form['price'])
        stock = int(request.form['stock'])

        image_filename = request.form.get('current_image', 'no-image.png')
        file = request.files.get('image')
        if file and file.filename != '':
            ext = file.filename.rsplit('.', 1)[1].lower()
            image_filename = f"{uuid.uuid4().hex}.{ext}"
            file.save(os.path.join(BASE_DIR, 'static', 'images', image_filename))

        try:
            cursor.execute(
                "UPDATE Товар SET Название=?, ТипМерча=?, АнимеТайтл=?, Цена=?, ОстатокНаСкладе=?, Картинка=? WHERE ID_Товара=?",
                (name, p_type, anime, price, stock, image_filename, product_id)
            )
            conn.commit()
            flash('Товар успешно обновлен!', 'success')
            return redirect(url_for('admin_products'))
        except Exception as e:
            conn.rollback()
            flash(f'Ошибка при обновлении: {e}', 'error')
        finally:
            conn.close()

    row = cursor.execute(
        "SELECT ID_Товара, Название, ТипМерча, АнимеТайтл, Цена, ОстатокНаСкладе, Картинка FROM Товар WHERE ID_Товара = ?",
        (product_id,)).fetchone()
    conn.close()

    if not row:
        flash('Товар не найден', 'error')
        return redirect(url_for('admin_products'))

    product = {
        'id': row[0],
        'name': row[1],
        'type': row[2],
        'anime': row[3],
        'price': float(row[4]),
        'stock': row[5],
        'image': row[6] if row[6] else 'no-image.png'
    }

    return render_template('edit_product.html', product=product)


@app.route('/admin/delete_product/<int:product_id>', methods=['POST'])
def delete_product(product_id):
    if not session.get('is_admin'):
        return redirect(url_for('login'))

    conn = get_db_connection()
    cursor = conn.cursor()
    try:
        cursor.execute("DELETE FROM Товар WHERE ID_Товара = ?", (product_id,))
        conn.commit()
        flash('Товар успешно удален!', 'success')
    except Exception as e:
        conn.rollback()
        flash(f'Нельзя удалить товар, так как он уже есть в заказах клиентов! ({e})', 'error')
    finally:
        conn.close()

    return redirect(url_for('admin_products'))


# --- ТЕХПОДДЕРЖКА (ЧАТ) ---
@app.route('/send_message', methods=['POST'])
def send_message():
    message_text = request.form.get('message')
    if message_text:
        messages = load_messages()

        # Определяем, кто отправитель
        if session.get('is_admin'):
            sender = 'Админ'
        else:
            sender = session.get('user_name', 'Гость')

        messages.append({
            'sender': sender,
            'text': message_text,
            'time': datetime.now().strftime('%d.%m.%Y %H:%M')
        })
        save_messages(messages)

    # Возвращаем туда, откуда пришли
    if session.get('is_admin'):
        return redirect(url_for('admin_messages'))
    return redirect(request.referrer or url_for('index'))


@app.route('/admin/messages')
def admin_messages():
    if not session.get('is_admin'):
        return redirect(url_for('login'))

    messages = load_messages()
    return render_template('admin_messages.html', messages=messages)


@app.route('/admin/clear_messages', methods=['POST'])
def clear_messages():
    if not session.get('is_admin'):
        return redirect(url_for('login'))

    save_messages([])
    flash('Все сообщения удалены!', 'success')
    return redirect(url_for('admin_messages'))


if __name__ == '__main__':
    app.run(debug=True)