import json
import os
import sqlite3
from datetime import date

from sqlalchemy import desc

from flask import Flask, abort
from flask_login import LoginManager, login_user, logout_user
from werkzeug.utils import secure_filename

from forms.user import RegisterForm, LoginForm
from data.users import User

from flask import render_template, redirect, url_for
from flask_login import login_required, current_user
from data import db_session
from data.trips import Trip
from data.points import TripPoint
from forms.step_1_form import StepFirstForm
from flask import jsonify, request

app = Flask(__name__)
login_manager = LoginManager()
login_manager.init_app(app)
app.config['SECRET_KEY'] = 'yandexlyceum_secret_key'
UPLOAD_FOLDER = "static/uploads/"

MONTHS_RU = [
    'января', 'февраля', 'марта', 'апреля', 'мая', 'июня',
    'июля', 'августа', 'сентября', 'октября', 'ноября', 'декабря'
]


def parse_point_date(value):
    """Превращает строку из точки маршрута в date."""
    if not value:
        return None
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def format_date_ru(value, with_year=False):
    """Форматирует дату по-русски: 12 мая или 12 мая 2027."""
    parsed = parse_point_date(value)
    if not parsed:
        return ''
    text = f'{parsed.day} {MONTHS_RU[parsed.month - 1]}'
    if with_year:
        text += f' {parsed.year}'
    return text


def validate_points(points_list, require_at_least_one=False):
    """Проверяет точки маршрута перед сохранением."""
    if not isinstance(points_list, list):
        return 'Не удалось прочитать список точек маршрута.'

    if not points_list:
        if require_at_least_one:
            return 'Добавьте хотя бы одну точку маршрута.'
        return None

    seen_arrivals = set()

    for item in points_list:
        if not isinstance(item, dict):
            return 'Не удалось прочитать список точек маршрута.'

        destination = (item.get('destination') or '').strip()
        if not destination:
            return 'Укажите город для каждой точки маршрута.'

        arrival = parse_point_date(item.get('arrival_time'))
        departure = parse_point_date(item.get('departure_time'))

        if not arrival:
            return f'Укажите дату приезда для города {destination}.'
        if not departure:
            return f'Укажите дату отъезда для города {destination}.'
        if departure < arrival:
            return f'В городе {destination} дата отъезда раньше даты приезда.'
        if arrival in seen_arrivals:
            return 'На одну дату нельзя добавить два города.'
        seen_arrivals.add(arrival)

    # Города не должны повторяться. Исключение — возврат в стартовый город
    # последней точкой маршрута.
    ordered = []
    for item in points_list:
        arrival = parse_point_date(item['arrival_time'])
        departure = parse_point_date(item['departure_time'])
        ordered.append((
            arrival,
            departure or arrival,
            item['destination'].strip().lower()
        ))

    ordered.sort(key=lambda item: (item[0], item[1]))
    cities = [item[2] for item in ordered]

    if len(cities) >= 2:
        first_city = cities[0]
        last_city = cities[-1]

        if first_city == last_city:
            if len(cities) < 3:
                return 'Нельзя добавить стартовый город дважды без промежуточных городов.'

            middle_cities = cities[1:-1]
            if first_city in middle_cities:
                return 'Стартовый город может быть только первым и последним.'
            if len(set(middle_cities)) != len(middle_cities):
                return 'В маршруте не должно быть повторяющихся городов.'
        elif len(set(cities)) != len(cities):
            return 'В маршруте не должно быть повторяющихся городов. Повторить можно только стартовый город в конце.'

    return None


@login_manager.user_loader
def load_user(user_id):
    db_sess = db_session.create_session()
    user = db_sess.get(User, user_id)
    return user


@app.route('/logout')
@login_required
def logout():
    logout_user()
    return redirect("/")


def main():
    port = int(os.environ.get("PORT", 5000))
    db_session.global_init("db/trevel.db")
    app.run(host='0.0.0.0', port=port)


@app.route('/', methods=['GET', 'POST'])
def index():
    # Создаем оба экземпляра форм для главной страницы
    login_form = LoginForm()
    register_form = RegisterForm()

    db_sess = db_session.create_session()

    message = ""
    show_modal = None

    # --- ОБРАБОТКА ВХОДА (LOGIN) ---
    if 'submit_login' in request.form:
        if login_form.validate_on_submit():
            user = db_sess.query(User).filter(User.email == login_form.email.data).first()
            if user and user.check_password(login_form.password.data):
                login_user(user, remember=login_form.remember_me.data)
                return redirect('/')

            message = "Неправильный логин или пароль"
            show_modal = "loginModal"
        else:
            show_modal = "loginModal"

    # --- ОБРАБОТКА РЕГИСТРАЦИИ (REGISTER) ---
    elif 'submit_register' in request.form:
        if register_form.validate_on_submit():
            # Проверка совпадения паролей
            if register_form.password.data != register_form.password_again.data:
                message = "Пароли не совпадают"
                show_modal = "registerModal"
            else:
                # Проверка уникальности Email
                if db_sess.query(User).filter(User.email == register_form.email.data).first():
                    message = "Такой пользователь уже есть"
                    show_modal = "registerModal"
                else:
                    # Создание пользователя
                    user = User(
                        name=register_form.name.data,
                        email=register_form.email.data,
                        about=register_form.about.data
                    )
                    # Обработка аватара
                    if register_form.file.data:
                        file = register_form.file.data
                        filename = secure_filename(file.filename)
                        file.save(os.path.join(UPLOAD_FOLDER, filename))
                        user.file = filename

                    user.set_password(register_form.password.data)
                    db_sess.add(user)
                    db_sess.commit()
                    login_user(user)
                    return redirect('/')
        else:
            show_modal = "registerModal"

    trips = None
    if current_user.is_authenticated:
        trips = db_sess.query(Trip).filter(current_user.id == Trip.user_id).all()

    # Рендерим главную страницу и передаем туда обе формы и метки ошибок
    return render_template('index.html',
                           login_form=login_form,
                           register_form=register_form,
                           message=message,
                           Icon='static/icon',
                           show_modal=show_modal,
                           trips=trips)


@app.route('/step_1', methods=['GET', 'POST'])
@login_required
def step_1():
    form = StepFirstForm()
    today = date.today().isoformat()

    if form.validate_on_submit():
        raw_points = form.points_data.data
        try:
            points_list = json.loads(raw_points) if raw_points else []
        except (TypeError, json.JSONDecodeError):
            points_list = []

        points_error = validate_points(
            points_list,
            require_at_least_one=bool(form.next_step.data)
        )
        if points_error:
            return render_template(
                'step_1.html',
                form=form,
                today=today,
                points_error=points_error
            )

        db_sess = db_session.create_session()

        # 1. Создаем новую поездку для текущего пользователя
        new_trip = Trip(
            user_id=current_user.id,
            title=form.title.data
        )
        db_sess.add(new_trip)
        db_sess.flush()  # Получаем id новой поездки до финального сохранения

        # 2. Сохраняем точки маршрута
        for index, item in enumerate(points_list):
            point = TripPoint(
                trip_id=new_trip.id,
                sequence_order=index + 1,
                destination=item['destination'].strip(),
                arrival_time=item['arrival_time'],
                departure_time=item['departure_time']
            )
            db_sess.add(point)

        # 3. Проверяем, какая кнопка была нажата
        if form.next_step.data:
            new_trip.step = 2
            db_sess.commit()
            return redirect(url_for('step_2', id=new_trip.id))
        elif form.exit_step.data:
            new_trip.step = 1
            db_sess.commit()
            return redirect(url_for('index'))
        db_sess.commit()



    return render_template('step_1.html', form=form, today=today)


@app.route('/api/trip/<int:trip_id>/add_member', methods=['POST'])
@login_required
def add_trip_member(trip_id):
    data = request.get_json() or {}
    identifier = data.get('identifier', '').strip()

    if not identifier:
        return jsonify({'ok': False, 'error': 'Введите имя или email'}), 400

    db_sess = db_session.create_session()
    trip = db_sess.query(Trip).get(trip_id)

    if not trip or trip.user_id != current_user.id:
        return jsonify({'ok': False, 'error': 'Поездка не найдена или нет прав'}), 403

    user = db_sess.query(User).filter(
        (User.email == identifier) | (User.name == identifier)
    ).first()

    if not user:
        return jsonify({'ok': False, 'error': 'Пользователь не найден'}), 404

    if user.id == current_user.id:
        return jsonify({'ok': False, 'error': 'Вы уже являетесь создателем поездки'}), 400

    if user in trip.members:
        return jsonify({'ok': False, 'error': 'Этот участник уже добавлен'}), 400

    trip.members.append(user)
    db_sess.commit()

    return jsonify({'ok': True, 'id': user.id, 'name': user.name})


@app.route('/api/trip/<int:trip_id>/remove_member/<int:user_id>', methods=['POST'])
@login_required
def remove_trip_member(trip_id, user_id):
    db_sess = db_session.create_session()
    trip = db_sess.query(Trip).get(trip_id)

    if not trip or trip.user_id != current_user.id:
        return jsonify({'ok': False, 'error': 'Нет прав'}), 403

    user = db_sess.query(User).get(user_id)
    if user and user in trip.members:
        trip.members.remove(user)
        db_sess.commit()

    return jsonify({'ok': True})


@app.route('/api/trip/<int:trip_id>/delete', methods=['POST'])
@login_required
def delete_trip(trip_id):
    db_sess = db_session.create_session()
    trip = db_sess.query(Trip).filter(
        Trip.id == trip_id,
        Trip.user_id == current_user.id
    ).first()

    if not trip:
        return jsonify({'ok': False, 'error': 'Поездка не найдена или нет прав'}), 404

    db_sess.delete(trip)
    db_sess.commit()

    return jsonify({'ok': True})


@app.route('/step_1_count/<int:id>', methods=['GET', 'POST'])
@login_required
def count_step_1(id):
    form = StepFirstForm()
    today = date.today().isoformat()
    db_sess = db_session.create_session()
    trips = db_sess.query(Trip).filter(Trip.id == id, Trip.user_id == current_user.id).first()
    if not trips:
        abort(404)

    if request.method == "GET":
        form.title.data = trips.title
        db_points = db_sess.query(TripPoint).filter(TripPoint.trip_id == trips.id).order_by(
            TripPoint.sequence_order).all()
        points_list = [
            {
                "destination": p.destination,
                "arrival_time": str(p.arrival_time),
                "departure_time": str(p.departure_time) if p.departure_time else ""
            }
            for p in db_points
        ]
        form.points_data.data = json.dumps(points_list, ensure_ascii=False)

    if form.validate_on_submit():
        raw_points = form.points_data.data
        try:
            points_list = json.loads(raw_points) if raw_points else []
        except (TypeError, json.JSONDecodeError):
            points_list = []

        points_error = validate_points(
            points_list,
            require_at_least_one=bool(form.next_step.data)
        )
        if points_error:
            return render_template(
                'step_1.html',
                title='Продолжение',
                form=form,
                today=today,
                points_error=points_error
            )

        trips.title = form.title.data

        # Удаляем старые точки этой поездки и записываем обновленный список (как в step_1)
        db_sess.query(TripPoint).filter(TripPoint.trip_id == trips.id).delete()
        for index, item in enumerate(points_list):
            point = TripPoint(
                trip_id=trips.id,
                sequence_order=index + 1,
                destination=item['destination'].strip(),
                arrival_time=item['arrival_time'],
                departure_time=item['departure_time']
            )
            db_sess.add(point)

        if form.next_step.data:
            trips.step = 2
            db_sess.commit()
            return redirect(url_for('step_2', id=trips.id))
        elif form.exit_step.data:
            trips.step = 1
            db_sess.commit()
            return redirect(url_for('index'))
        db_sess.commit()

    return render_template(
        'step_1.html',
        title='Продолжение',
        form=form,
        today=today
    )


@app.route('/step_2/<int:id>')
@login_required
def step_2(id):
    db_sess = db_session.create_session()
    trip = db_sess.query(Trip).filter(
        Trip.id == id,
        Trip.user_id == current_user.id
    ).first()
    if not trip:
        abort(404)

    points = (
        db_sess.query(TripPoint)
        .filter(TripPoint.trip_id == trip.id)
        .order_by(TripPoint.arrival_time, TripPoint.departure_time, TripPoint.id)
        .all()
    )

    if not points:
        return redirect(url_for('count_step_1', id=trip.id))

    route_points = []
    trip_dates = []

    for index, point in enumerate(points):
        arrival = parse_point_date(point.arrival_time)
        departure = parse_point_date(point.departure_time)

        if arrival:
            trip_dates.append(arrival)
        if departure:
            trip_dates.append(departure)

        next_arrival = None
        if index + 1 < len(points):
            next_arrival = parse_point_date(points[index + 1].arrival_time)

        # Если дата отъезда не указана, считаем, что город покинули
        # в день приезда в следующий город.
        end_date = departure or next_arrival

        nights = None
        if arrival and end_date and end_date >= arrival:
            nights = (end_date - arrival).days

        route_points.append({
            'number': index + 1,
            'destination': point.destination,
            'arrival': format_date_ru(arrival),
            'departure': format_date_ru(departure),
            'nights': nights,
        })

    first_date = min(trip_dates) if trip_dates else None
    last_date = max(trip_dates) if trip_dates else None

    date_range = ''
    total_days = None
    total_nights = None
    if first_date and last_date:
        total_days = (last_date - first_date).days + 1
        total_nights = (last_date - first_date).days

        if first_date == last_date:
            date_range = format_date_ru(first_date, True)
        elif first_date.year == last_date.year and first_date.month == last_date.month:
            date_range = (
                f'{first_date.day}–{last_date.day} '
                f'{MONTHS_RU[last_date.month - 1]} {last_date.year}'
            )
        elif first_date.year == last_date.year:
            date_range = f'{format_date_ru(first_date)} — {format_date_ru(last_date, True)}'
        else:
            date_range = f'{format_date_ru(first_date, True)} — {format_date_ru(last_date, True)}'
    elif first_date:
        date_range = format_date_ru(first_date, True)

    route_line = ' → '.join(point.destination for point in points)

    return render_template(
        'step_2.html',
        trip=trip,
        route_points=route_points,
        date_range=date_range,
        route_line=route_line,
        total_days=total_days,
        total_nights=total_nights
    )

@app.route('/api/check_user', methods=['POST'])
def check_user():
    data = request.get_json()
    identifier = data.get('identifier', '').strip()

    if not identifier:
        return jsonify({'ok': False, 'error': 'Введите имя или email'}), 400

    db_sess = db_session.create_session()
    user = db_sess.query(User).filter(
        (User.email == identifier) | (User.name == identifier)
    ).first()

    if not user:
        return jsonify({'ok': False, 'error': 'Пользователь не найден'}), 404

    if current_user.is_authenticated and user.id == current_user.id:
        return jsonify({'ok': False, 'error': 'Вы уже являетесь создателем маршрута'}), 400

    return jsonify({
        'ok': True,
        'id': user.id,
        'name': user.name
    })
if __name__ == '__main__':
    main()
