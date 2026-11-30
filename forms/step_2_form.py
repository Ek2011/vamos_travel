from flask_wtf import FlaskForm
from wtforms import SubmitField


class StepSecondForm(FlaskForm):
    exit_step = SubmitField('Сохранить')
    back_step = SubmitField('Да')
