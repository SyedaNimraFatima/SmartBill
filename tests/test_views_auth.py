"""Login check and password handling in smartbillapp/views.py. Runs without PostgreSQL."""
import os

import django

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "smartbillproject.settings")
django.setup()

from django.contrib.auth.hashers import make_password  # noqa: E402
from django.http import HttpResponse  # noqa: E402
from django.test import RequestFactory  # noqa: E402

from smartbillapp import views  # noqa: E402


@views.custom_login_required
def protected(request):
    return HttpResponse("ok")


def _request(method, logged_in):
    req = getattr(RequestFactory(), method)("/x/")
    req.session = {"is_authenticated": True} if logged_in else {}
    return req


def test_logged_out_page_load_redirects_to_login():
    resp = protected(_request("get", logged_in=False))
    assert resp.status_code == 302 and resp["Location"] == "/login/"


def test_logged_out_script_request_gets_json_error():
    resp = protected(_request("post", logged_in=False))
    assert resp.status_code == 401 and b"session has expired" in resp.content


def test_logged_in_request_reaches_the_view():
    assert protected(_request("post", logged_in=True)).content == b"ok"


def test_decorator_keeps_the_view_name():
    assert protected.__name__ == "protected"


def test_every_view_except_login_and_logout_requires_login():
    import inspect
    src = inspect.getsource(views)
    open_views = {"login_view", "logout_view"}
    for name, fn in vars(views).items():
        if inspect.isfunction(fn) and fn.__module__ == views.__name__ and name not in open_views:
            params = list(inspect.signature(fn).parameters)
            if params[:1] == ["request"]:
                assert f"@custom_login_required\ndef {name}(" in src or \
                       f"@custom_login_required\n@require_GET\ndef {name}(" in src, name


def test_hashed_password_is_checked_without_touching_the_database():
    stored = make_password("demo123")
    assert views._password_matches("demo.user", "demo123", stored)
    assert not views._password_matches("demo.user", "wrong", stored)


def test_wrong_plain_text_password_is_rejected():
    assert not views._password_matches("demo.user", "wrong", "demo123")
