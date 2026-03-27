from celery import Celery
from celery.schedules import crontab


def make_celery(app):
    celery = Celery(app.import_name)

    celery.conf.update(
        broker_url=app.config['CELERY_BROKER_URL'],
        result_backend=app.config['CELERY_RESULT_BACKEND'],
        beat_schedule={
            'daily-deadline-reminders': {
                'task': 'app.send_deadline_reminders',
                'schedule': crontab(hour=9, minute=0),
                # 'schedule' : 30.0,
            },
            'monthly-activity-report': {
                'task': 'app.send_monthly_report',
                'schedule': crontab(day_of_month=1, hour=10, minute=0),
                # 'schedule' : 30.0,
            },
        },
        timezone='Asia/Kolkata'
    )

    class ContextTask(celery.Task):
        def __call__(self, *args, **kwargs):
            with app.app_context():
                return self.run(*args, **kwargs)

    celery.Task = ContextTask
    return celery