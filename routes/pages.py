"""HTML page routes for LifeLink."""

from flask import Blueprint, render_template

pages_bp = Blueprint("pages", __name__)


@pages_bp.route("/")
def home():
    return render_template("index.html", active_page="home")


@pages_bp.route("/register")
def register():
    return render_template("register.html", active_page="register")


@pages_bp.route("/find-donors")
def find_donors():
    return render_template("find_donors.html", active_page="find_donors")


@pages_bp.route("/emergency")
def emergency():
    return render_template("emergency.html", active_page="emergency")


@pages_bp.route("/track")
def track():
    return render_template("track.html", active_page="track")


@pages_bp.route("/awareness")
def awareness():
    return render_template("awareness.html", active_page="awareness")


@pages_bp.route("/admin")
def admin():
    return render_template("admin.html", active_page="admin")
