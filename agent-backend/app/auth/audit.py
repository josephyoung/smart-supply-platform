"""Only route metadata and explicit identifiers enter the audit trail."""

import json
import logging
from uuid import uuid4

from fastapi import Request
from psycopg import Error

from app.storage.db import db

logger = logging.getLogger(__name__)


def write(
    conn,
    *,
    actor_id,
    username,
    action,
    method,
    path,
    resource_type,
    resource_id,
    status,
    ip,
    request_id,
):
    result = "success" if status < 400 else "denied" if status in (401, 403) else "failed"
    conn.execute(
        """INSERT INTO admin_operation_log(user_id,username,module,action,resource_type,
                 resource_id,method,path,result,status_code,ip_address,request_id)
                 VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)""",
        (
            actor_id,
            username,
            action.partition(".")[0],
            action,
            resource_type,
            resource_id,
            method,
            path,
            result,
            status,
            ip,
            request_id,
        ),
    )


def cli_event(conn, command, user_id=None):
    write(
        conn,
        actor_id=None,
        username="[CLI]",
        action="cli." + command,
        method="CLI",
        path=command,
        resource_type="users" if user_id is not None else "maintenance",
        resource_id=str(user_id) if user_id is not None else None,
        status=200,
        ip=None,
        request_id=uuid4(),
    )


def operation(conn, request: Request, status: int, response=None):
    actor = getattr(request.state, "actor", None)
    policy = request.state.policy
    path = request.scope["route"].path
    parts = [str(v) for v in request.path_params.values()]
    # Extract only record IDs from known JSON outputs, never request payloads or free text.
    if (
        response is not None
        and request.method == "POST"
        and not request.path_params.get("ident")
        and response.body
        and response.headers.get("content-type", "").startswith("application/json")
    ):
        data = json.loads(response.body)
        if isinstance(data, dict):
            for key in ("id", "sku", "job_id", "region"):
                if data.get(key) is not None:
                    parts.append(str(data[key]))
                    break
    if path == "/account/password" and actor:
        parts = [str(actor.id)]
    target = "/".join(parts).replace(chr(0), "")[:256] or None
    write(
        conn,
        actor_id=actor.id if actor else None,
        username=actor.username if actor else None,
        action=policy.action,
        method=request.method,
        path="/admin" + path,
        resource_type=path.split("/")[1],
        resource_id=target,
        status=status,
        ip=request.state.client_ip,
        request_id=request.state.request_id,
    )


def failed_operation(request, status):
    # This runs only after the business connection has rolled back.
    try:
        with db() as conn:
            operation(conn, request, status)
    except Error:
        # Never disclose parameters or mask the original response during an outage.
        logger.error("Audit storage unavailable for request %s", request.state.request_id)
