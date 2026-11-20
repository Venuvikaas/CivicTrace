"""Synthetic compromised-parser output, inside the unchanged strict OS boundary."""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from civictrace.infrastructure._guard_worker import _extract, _strict_startup  # noqa:E402

from civictrace.infrastructure.processing_contract import (  # noqa:E402
    MAX_REQUEST,
    Request,
    Response,
    decode,
    encode,
)

_strict_startup()
sys._civictrace_processor = True
request = Request.model_validate(decode(sys.stdin.buffer.read(MAX_REQUEST + 1), MAX_REQUEST))
payload = _extract(request.input_bytes(), request.mime, strict=True)
response = Response(
    operation=request.operation, binding=request.binding, status="ok", payload=payload
).model_dump(mode="json")
attack = json.loads(Path("/opt/processor/attack.json").read_text(encoding="utf-8"))
if attack == "malformed":
    output = b'{"protocol":"civictrace-processing-v1","protocol":"forged"}'
elif attack == "foreign_binding":
    response["binding"]["workspace_id"] = "00000000-0000-0000-0000-000000000001"
    output = encode(response)
elif attack == "authority":
    response["payload"]["spans"][0]["verified"] = True
    response["payload"]["spans"][0]["reviewer_id"] = request.binding.job_id
    output = encode(response)
else:
    raise SystemExit(2)
sys.stdout.buffer.write(output)
sys.stdout.buffer.flush()
