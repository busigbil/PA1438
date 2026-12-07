# locustfile.py
import random
import psycopg2
import time
import uuid
import os
import json
from locust import HttpUser, task, between, events


# Load users from database
def load_users():
    conn = psycopg2.connect(
        database="users_db",
        user="postgres",
        password="postgres",
        host=os.environ.get('DATABASE_HOST', 'localhost'),
        port=5432
    )
    cursor = conn.cursor()
    cursor.execute("SELECT username FROM users")
    rows = cursor.fetchall()
    cursor.close()
    conn.close()
    return [row[0] for row in rows] # list comprehension, take first column in returned list of rows.


HOST_URL = os.environ.get("HOST_URL", "http://localhost:5000")
USERNAMES = load_users()


class LoginUser(HttpUser):
    """
    Send login-requests and log request-data for each route.
    """
    host = HOST_URL
    wait_time = between(1, 5)

    def on_start(self):
        self.username = random.choice(USERNAMES)

    @task
    def login(self):
        request_id = str(uuid.uuid4())
        headers = {"X-Request-ID": request_id}

        context = {
            "request_id": request_id,
        }

        # Measure render login page: GET /
        with self.client.get("/",
                             headers=headers,
                             name="/",
                             catch_response=True,
                             context=context,
                             ) as index_response:
            if index_response.status_code == 200:
                index_response.success()
            else:
                error_detail = str(
                    getattr(index_response, 'error', None) or index_response.text[:100])
                index_response.failure(
                    f"Index failed - status {index_response.status_code}: {error_detail}")

        # Measure login: POST /login
        with self.client.post("/login", data={
            "username": self.username,
            "password": "Test1234!"
        },
            headers=headers,
            allow_redirects=False,
            catch_response=True,
            context=context,
        ) as login_response:
            if login_response.status_code == 302:
                login_response.success()
            else:
                error_detail = str(
                    getattr(login_response, 'error', None) or login_response.text[:100])
                login_response.failure(
                    f"Login failed - status {login_response.status_code}: {error_detail}")

        # Measure render user page: GET /home
        with self.client.get("/home",
                             headers=headers,
                             name="/home",
                             catch_response=True,
                             context=context,
                             ) as home_response:
            if home_response.status_code == 200:
                home_response.success()
            else:
                error_detail = str(
                    getattr(home_response, 'error', None) or home_response.text[:100])
                home_response.failure(
                    f"Home failed - status {home_response.status_code}: {error_detail}")
            self.client.cookies.clear()



### LOG REQUEST DATA ###

RESULTS_PATH = "/data/locust_log.jsonl"
results = []


@events.request.add_listener
def on_request(request_type, name, response_time, response_length, response,
               context, exception, start_time, **kwargs):
    """
    Data is added to results-list on each request.
    """
    results.append({
        "start_time": start_time,
        "request_id": context.get("request_id"),
        "path": name,
        "response_time_ms": response_time,
        "exception": str(exception) if exception else None,
    })


@events.report_to_master.add_listener
def on_report_to_master(client_id, data):
    """
    List with request data is sent to Locust master.
    """
    data["results"] = results.copy()
    results.clear()


@events.worker_report.add_listener
def on_worker_report(client_id, data):
    """
    Locust master receives request data from workers and writes to json-file.
    """
    batch = data["results"]
    if not batch:
        return
    with open(RESULTS_PATH, "a") as f:
        for entry in batch:
            f.write(json.dumps(entry) + "\n")


@events.test_stop.add_listener
def save_remaining(environment, **kwargs):
    """
    Last results are written to json-file when test ends.
    """
    is_worker = environment.parsed_options and getattr(environment.parsed_options, "worker", False)
    if is_worker or not results:
        return  # workers ska aldrig skriva direkt till fil
    with open(RESULTS_PATH, "a") as f:
        for entry in results:
            f.write(json.dumps(entry) + "\n")
    results.clear()


# Return state to custom endpoint
test_status = {"status": "Stopped"}

@events.init.add_listener
def on_locust_init(environment, **kwargs):
    """
    Inititate custom route in web UI, 
    to return when test is starting and stopping.
    """
    if environment.web_ui:
        @environment.web_ui.app.route("/ansible_status")
        def ansible_status():
            return jsonify(test_status)

@events.spawning_complete.add_listener
def on_spawning_complete(user_count, **kwargs):
    test_status["status"] = "starting"

@events.test_stopping.add_listener
def on_test_stopping(environment, **kwargs):
    test_status["status"] = "stopping"

@events.test_stop.add_listener
def on_test_stop(environment, **kwargs):
    test_status["status"] = "stopped"
