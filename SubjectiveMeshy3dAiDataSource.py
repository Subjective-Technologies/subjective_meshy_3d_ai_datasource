import base64
import json
import mimetypes
import os
import re
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple
from urllib.parse import urlparse

import requests
from subjective_abstract_data_source_package import SubjectiveOnDemandDataSource

try:
    from brainboost_data_source_logger_package.BBLogger import BBLogger
except Exception:  # pragma: no cover - defensive fallback for thin test/runtime envs
    class BBLogger:  # type: ignore[override]
        @staticmethod
        def log(*args, **kwargs):
            return None

DEFAULT_BASE_URL = "https://api.meshy.ai"
DEFAULT_ACTION = "create_text_to_3d_preview"
DEFAULT_REQUEST_TIMEOUT_SECONDS = 120.0
DEFAULT_POLL_INTERVAL_SECONDS = 5.0
DEFAULT_MAX_WAIT_SECONDS = 1800.0
DEFAULT_DOWNLOAD_DIR = "downloads"
DOCUMENTATION_URL = "https://docs.meshy.ai/en/api"
ANIMATION_LIBRARY_URL = "https://docs.meshy.ai/en/api/animation"
USER_AGENT = "subjective-meshy-3d-ai-datasource/0.1.0"

IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
    ".gif",
    ".tif",
    ".tiff",
}
MODEL_EXTENSIONS = {
    ".glb",
    ".gltf",
    ".obj",
    ".fbx",
    ".stl",
    ".usdz",
    ".ply",
}
MODEL_MIME_OVERRIDES = {
    ".glb": "model/gltf-binary",
    ".gltf": "model/gltf+json",
    ".obj": "text/plain",
    ".fbx": "application/octet-stream",
    ".stl": "model/stl",
    ".usdz": "model/vnd.usdz+zip",
    ".ply": "application/octet-stream",
}
TERMINAL_STATUSES = {"SUCCEEDED", "FAILED", "CANCELED", "CANCELLED"}
INPUT_PATH_ALIASES = {
    "image_url": ("image_path", "image_file"),
    "texture_image_url": ("texture_image_path", "texture_image_file"),
    "image_style_url": ("image_style_path", "image_style_file"),
    "model_url": ("model_path", "model_file"),
}
INPUT_LIST_ALIASES = {
    "image_urls": ("image_paths", "image_files"),
    "reference_image_urls": ("reference_image_paths", "reference_image_files"),
}
OBJECT_PROMPT_ALIASES = ("object_prompt", "object_description")
OUTPUT_DIR_ALIASES = (
    "destination_path",
    "destination_directory",
    "object_output_dir",
    "objects_output_dir",
    "object_destination_path",
    "objects_destination_path",
    "destination_path_for_objects",
    "target_directory",
    "TARGET_DIRECTORY",
)
RESERVED_MESSAGE_KEYS = {
    "_action",
    "action",
    "resource",
    "operation",
    "stage",
    "mode",
    "task_id",
    "id",
    "wait_for_completion",
    "stream_updates",
    "include_events",
    "poll_interval",
    "poll_interval_seconds",
    "max_wait_seconds",
    "request_timeout",
    "request_timeout_seconds",
    "download_outputs",
    "download_extensions",
    "output_dir",
    "query",
    "body",
    "headers",
    "method",
    "path",
    "verify_ssl",
    "api_key",
    "content",
    "files",
    "output_directory",
    "object_prompt",
    "object_description",
    "destination_path",
    "destination_directory",
    "object_output_dir",
    "objects_output_dir",
    "object_destination_path",
    "objects_destination_path",
    "destination_path_for_objects",
    "target_directory",
    "TARGET_DIRECTORY",
}

CHECK_TASK_STATUS_ACTION = "check_task_status"
ACTION_STATUS_CHECK_ORDER = [
    "retrieve_text_to_3d",
    "retrieve_image_to_3d",
    "retrieve_multi_image_to_3d",
    "retrieve_retexture",
    "retrieve_remesh",
    "retrieve_rigging",
    "retrieve_animation",
    "retrieve_text_to_image",
    "retrieve_image_to_image",
]
CREATE_ACTIONS_WITH_OUTPUT_DIR = {
    "create_text_to_3d_preview",
    "create_text_to_3d_refine",
    "create_image_to_3d",
    "create_multi_image_to_3d",
    "create_remesh",
    "create_text_to_image",
    "create_image_to_image",
}
ACCOUNT_SYNC_LIST_ACTIONS = (
    "list_text_to_3d",
    "list_image_to_3d",
    "list_multi_image_to_3d",
    "list_retexture",
    "list_remesh",
)
ACCOUNT_SYNC_PAGE_SIZE = 50
DEFAULT_FBX_DOWNLOAD_ACTIONS = {
    "create_text_to_3d_preview",
    "create_text_to_3d_refine",
    "create_image_to_3d",
    "create_multi_image_to_3d",
    "create_remesh",
}
COMMON_CREATE_OUTPUTS = {
    "success": {"type": "bool", "label": "Success"},
    "task_id": {"type": "text", "label": "Task ID"},
    "final_task": {"type": "textarea", "label": "Final Task"},
    "downloaded_files": {"type": "textarea", "label": "Downloaded Files"},
    "error": {"type": "textarea", "label": "Error"},
}
ACTION_MODE_DEFINITIONS = {
    "Create Text to 3D Preview": {
        "request": {
            "prompt": {"type": "textarea", "label": "Prompt or Content", "required": True},
            "output_directory": {"type": "folder_path", "label": "Output Directory"},
        },
        "output": dict(COMMON_CREATE_OUTPUTS),
    },
    "Create Text to 3D Refine": {
        "request": {
            "task_id": {"type": "text", "label": "Task ID", "required": True},
            "texture_prompt": {"type": "textarea", "label": "Texture Prompt"},
            "output_directory": {"type": "folder_path", "label": "Output Directory"},
        },
        "output": dict(COMMON_CREATE_OUTPUTS),
    },
    "Create Image to 3D": {
        "request": {
            "image_path": {"type": "file_path", "label": "Image Path", "required": True},
            "output_directory": {"type": "folder_path", "label": "Output Directory"},
        },
        "output": dict(COMMON_CREATE_OUTPUTS),
    },
    "Create Multi Image to 3D": {
        "request": {
            "image_paths": {
                "type": "textarea",
                "label": "Image Paths",
                "required": True,
                "description": "Provide one local path or URL per line.",
            },
            "output_directory": {"type": "folder_path", "label": "Output Directory"},
        },
        "output": dict(COMMON_CREATE_OUTPUTS),
    },
    "Create Remesh": {
        "request": {
            "task_id": {"type": "text", "label": "Task ID", "required": True},
            "output_directory": {"type": "folder_path", "label": "Output Directory"},
        },
        "output": dict(COMMON_CREATE_OUTPUTS),
    },
    "Create Rigging": {
        "request": {
            "task_id": {"type": "text", "label": "Task ID", "required": True},
        },
        "output": dict(COMMON_CREATE_OUTPUTS),
    },
    "Create Animation": {
        "request": {
            "task_id": {"type": "text", "label": "Task ID", "required": True},
            "action_id": {
                "type": "text",
                "label": "Animation Action ID",
                "required": True,
                "description": "Meshy animation library action identifier.",
            },
        },
        "output": dict(COMMON_CREATE_OUTPUTS),
    },
    "Create Text to Image": {
        "request": {
            "prompt": {"type": "textarea", "label": "Prompt or Content", "required": True},
            "output_directory": {"type": "folder_path", "label": "Output Directory"},
        },
        "output": dict(COMMON_CREATE_OUTPUTS),
    },
    "Create Image to Image": {
        "request": {
            "image_path": {"type": "file_path", "label": "Image Path", "required": True},
            "prompt": {"type": "textarea", "label": "Prompt or Content", "required": True},
            "output_directory": {"type": "folder_path", "label": "Output Directory"},
        },
        "output": dict(COMMON_CREATE_OUTPUTS),
    },
    "Check Task Status": {
        "request": {
            "task_id": {"type": "text", "label": "Task ID", "required": True},
        },
        "output": {
            "success": {"type": "bool", "label": "Success"},
            "task_id": {"type": "text", "label": "Task ID"},
            "status": {"type": "text", "label": "Status"},
            "progress": {"type": "number", "label": "Progress"},
            "error": {"type": "textarea", "label": "Error"},
        },
    },
}


@dataclass(frozen=True)
class MeshyAction:
    name: str
    method: str
    path_template: str
    resource: str
    kind: str
    body_defaults: Dict[str, Any] = field(default_factory=dict)
    retrieve_path_template: Optional[str] = None
    stream_path_template: Optional[str] = None


_ACTION_SPECS = [
    ("create_text_to_3d_preview", "POST", "/openapi/v2/text-to-3d", "text_to_3d", "create", {"mode": "preview"}, "/openapi/v2/text-to-3d/{task_id}", "/openapi/v2/text-to-3d/{task_id}/stream"),
    ("create_text_to_3d_refine", "POST", "/openapi/v2/text-to-3d", "text_to_3d", "create", {"mode": "refine"}, "/openapi/v2/text-to-3d/{task_id}", "/openapi/v2/text-to-3d/{task_id}/stream"),
    ("retrieve_text_to_3d", "GET", "/openapi/v2/text-to-3d/{task_id}", "text_to_3d", "retrieve", {}, None, None),
    ("list_text_to_3d", "GET", "/openapi/v2/text-to-3d", "text_to_3d", "list", {}, None, None),
    ("delete_text_to_3d", "DELETE", "/openapi/v2/text-to-3d/{task_id}", "text_to_3d", "delete", {}, None, None),
    ("stream_text_to_3d", "GET", "/openapi/v2/text-to-3d/{task_id}/stream", "text_to_3d", "stream", {}, None, None),
    ("create_image_to_3d", "POST", "/openapi/v1/image-to-3d", "image_to_3d", "create", {}, "/openapi/v1/image-to-3d/{task_id}", "/openapi/v1/image-to-3d/{task_id}/stream"),
    ("retrieve_image_to_3d", "GET", "/openapi/v1/image-to-3d/{task_id}", "image_to_3d", "retrieve", {}, None, None),
    ("list_image_to_3d", "GET", "/openapi/v1/image-to-3d", "image_to_3d", "list", {}, None, None),
    ("delete_image_to_3d", "DELETE", "/openapi/v1/image-to-3d/{task_id}", "image_to_3d", "delete", {}, None, None),
    ("stream_image_to_3d", "GET", "/openapi/v1/image-to-3d/{task_id}/stream", "image_to_3d", "stream", {}, None, None),
    ("create_multi_image_to_3d", "POST", "/openapi/v1/multi-image-to-3d", "multi_image_to_3d", "create", {}, "/openapi/v1/multi-image-to-3d/{task_id}", "/openapi/v1/multi-image-to-3d/{task_id}/stream"),
    ("retrieve_multi_image_to_3d", "GET", "/openapi/v1/multi-image-to-3d/{task_id}", "multi_image_to_3d", "retrieve", {}, None, None),
    ("list_multi_image_to_3d", "GET", "/openapi/v1/multi-image-to-3d", "multi_image_to_3d", "list", {}, None, None),
    ("delete_multi_image_to_3d", "DELETE", "/openapi/v1/multi-image-to-3d/{task_id}", "multi_image_to_3d", "delete", {}, None, None),
    ("stream_multi_image_to_3d", "GET", "/openapi/v1/multi-image-to-3d/{task_id}/stream", "multi_image_to_3d", "stream", {}, None, None),
    ("create_retexture", "POST", "/openapi/v1/retexture", "retexture", "create", {}, "/openapi/v1/retexture/{task_id}", "/openapi/v1/retexture/{task_id}/stream"),
    ("retrieve_retexture", "GET", "/openapi/v1/retexture/{task_id}", "retexture", "retrieve", {}, None, None),
    ("list_retexture", "GET", "/openapi/v1/retexture", "retexture", "list", {}, None, None),
    ("delete_retexture", "DELETE", "/openapi/v1/retexture/{task_id}", "retexture", "delete", {}, None, None),
    ("stream_retexture", "GET", "/openapi/v1/retexture/{task_id}/stream", "retexture", "stream", {}, None, None),
    ("create_remesh", "POST", "/openapi/v1/remesh", "remesh", "create", {}, "/openapi/v1/remesh/{task_id}", "/openapi/v1/remesh/{task_id}/stream"),
    ("retrieve_remesh", "GET", "/openapi/v1/remesh/{task_id}", "remesh", "retrieve", {}, None, None),
    ("list_remesh", "GET", "/openapi/v1/remesh", "remesh", "list", {}, None, None),
    ("delete_remesh", "DELETE", "/openapi/v1/remesh/{task_id}", "remesh", "delete", {}, None, None),
    ("stream_remesh", "GET", "/openapi/v1/remesh/{task_id}/stream", "remesh", "stream", {}, None, None),
    ("create_rigging", "POST", "/openapi/v1/rigging", "rigging", "create", {}, "/openapi/v1/rigging/{task_id}", "/openapi/v1/rigging/{task_id}/stream"),
    ("retrieve_rigging", "GET", "/openapi/v1/rigging/{task_id}", "rigging", "retrieve", {}, None, None),
    ("delete_rigging", "DELETE", "/openapi/v1/rigging/{task_id}", "rigging", "delete", {}, None, None),
    ("stream_rigging", "GET", "/openapi/v1/rigging/{task_id}/stream", "rigging", "stream", {}, None, None),
    ("create_animation", "POST", "/openapi/v1/animations", "animation", "create", {}, "/openapi/v1/animations/{task_id}", "/openapi/v1/animations/{task_id}/stream"),
    ("retrieve_animation", "GET", "/openapi/v1/animations/{task_id}", "animation", "retrieve", {}, None, None),
    ("delete_animation", "DELETE", "/openapi/v1/animations/{task_id}", "animation", "delete", {}, None, None),
    ("stream_animation", "GET", "/openapi/v1/animations/{task_id}/stream", "animation", "stream", {}, None, None),
    ("create_text_to_image", "POST", "/openapi/v1/text-to-image", "text_to_image", "create", {}, "/openapi/v1/text-to-image/{task_id}", "/openapi/v1/text-to-image/{task_id}/stream"),
    ("retrieve_text_to_image", "GET", "/openapi/v1/text-to-image/{task_id}", "text_to_image", "retrieve", {}, None, None),
    ("list_text_to_image", "GET", "/openapi/v1/text-to-image", "text_to_image", "list", {}, None, None),
    ("delete_text_to_image", "DELETE", "/openapi/v1/text-to-image/{task_id}", "text_to_image", "delete", {}, None, None),
    ("stream_text_to_image", "GET", "/openapi/v1/text-to-image/{task_id}/stream", "text_to_image", "stream", {}, None, None),
    ("create_image_to_image", "POST", "/openapi/v1/image-to-image", "image_to_image", "create", {}, "/openapi/v1/image-to-image/{task_id}", "/openapi/v1/image-to-image/{task_id}/stream"),
    ("retrieve_image_to_image", "GET", "/openapi/v1/image-to-image/{task_id}", "image_to_image", "retrieve", {}, None, None),
    ("list_image_to_image", "GET", "/openapi/v1/image-to-image", "image_to_image", "list", {}, None, None),
    ("delete_image_to_image", "DELETE", "/openapi/v1/image-to-image/{task_id}", "image_to_image", "delete", {}, None, None),
    ("stream_image_to_image", "GET", "/openapi/v1/image-to-image/{task_id}/stream", "image_to_image", "stream", {}, None, None),
    ("get_balance", "GET", "/openapi/v1/balance", "balance", "utility", {}, None, None),
]
ACTION_DEFINITIONS = {
    name: MeshyAction(name, method, path, resource, kind, defaults, retrieve_path, stream_path)
    for name, method, path, resource, kind, defaults, retrieve_path, stream_path in _ACTION_SPECS
}
ACTION_ALIASES = {
    "text_to_3d_preview": "create_text_to_3d_preview",
    "text_to_3d_refine": "create_text_to_3d_refine",
    "image_to_3d": "create_image_to_3d",
    "multi_image_to_3d": "create_multi_image_to_3d",
    "text_to_texture": "create_retexture",
    "retexture": "create_retexture",
    "remesh": "create_remesh",
    "rigging": "create_rigging",
    "animation": "create_animation",
    "animations": "create_animation",
    "text_to_image": "create_text_to_image",
    "image_to_image": "create_image_to_image",
    "balance": "get_balance",
    "check_task_status": CHECK_TASK_STATUS_ACTION,
    "status": CHECK_TASK_STATUS_ACTION,
}
RESOURCE_ACTIONS = {
    "text_to_3d": {"retrieve": "retrieve_text_to_3d", "list": "list_text_to_3d", "delete": "delete_text_to_3d", "stream": "stream_text_to_3d"},
    "image_to_3d": {"create": "create_image_to_3d", "retrieve": "retrieve_image_to_3d", "list": "list_image_to_3d", "delete": "delete_image_to_3d", "stream": "stream_image_to_3d"},
    "multi_image_to_3d": {"create": "create_multi_image_to_3d", "retrieve": "retrieve_multi_image_to_3d", "list": "list_multi_image_to_3d", "delete": "delete_multi_image_to_3d", "stream": "stream_multi_image_to_3d"},
    "retexture": {"create": "create_retexture", "retrieve": "retrieve_retexture", "list": "list_retexture", "delete": "delete_retexture", "stream": "stream_retexture"},
    "remesh": {"create": "create_remesh", "retrieve": "retrieve_remesh", "list": "list_remesh", "delete": "delete_remesh", "stream": "stream_remesh"},
    "rigging": {"create": "create_rigging", "retrieve": "retrieve_rigging", "delete": "delete_rigging", "stream": "stream_rigging"},
    "animation": {"create": "create_animation", "retrieve": "retrieve_animation", "delete": "delete_animation", "stream": "stream_animation"},
    "text_to_image": {"create": "create_text_to_image", "retrieve": "retrieve_text_to_image", "list": "list_text_to_image", "delete": "delete_text_to_image", "stream": "stream_text_to_image"},
    "image_to_image": {"create": "create_image_to_image", "retrieve": "retrieve_image_to_image", "list": "list_image_to_image", "delete": "delete_image_to_image", "stream": "stream_image_to_image"},
    "balance": {"retrieve": "get_balance", "get": "get_balance"},
}
RESOURCE_ALIASES = {
    "text-to-3d": "text_to_3d",
    "image-to-3d": "image_to_3d",
    "multi-image-to-3d": "multi_image_to_3d",
    "text-to-texture": "retexture",
    "animations": "animation",
    "text-to-image": "text_to_image",
    "image-to-image": "image_to_image",
}
OPERATION_ALIASES = {
    "generate": "create",
    "submit": "create",
    "post": "create",
    "get": "retrieve",
    "fetch": "retrieve",
    "read": "retrieve",
    "index": "list",
    "remove": "delete",
    "watch": "stream",
}


class SubjectiveMeshy3dAiDataSource(SubjectiveOnDemandDataSource):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        conn = getattr(self, "_connection", {}) or {}
        params = self.params if isinstance(self.params, dict) else {}

        self.api_key = (
            conn.get("api_key")
            or conn.get("meshy_api_key")
            or params.get("api_key")
            or params.get("meshy_api_key")
            or os.getenv("MESHY_API_KEY")
        )
        self.base_url = str(
            conn.get("base_url")
            or conn.get("endpoint")
            or params.get("base_url")
            or params.get("endpoint")
            or os.getenv("MESHY_BASE_URL")
            or DEFAULT_BASE_URL
        ).rstrip("/")
        self.default_action = (
            self._normalize_action_name(conn.get("default_action"))
            or self._normalize_action_name(params.get("default_action"))
            or DEFAULT_ACTION
        )
        self.request_timeout_seconds = self._coerce_float(
            conn.get("request_timeout_seconds", conn.get("request_timeout"))
            or params.get("request_timeout_seconds", params.get("request_timeout")),
            default=DEFAULT_REQUEST_TIMEOUT_SECONDS,
            min_value=1.0,
        )
        self.poll_interval_seconds = self._coerce_float(
            conn.get("poll_interval_seconds", conn.get("poll_interval"))
            or params.get("poll_interval_seconds", params.get("poll_interval")),
            default=DEFAULT_POLL_INTERVAL_SECONDS,
            min_value=0.25,
        )
        self.max_wait_seconds = self._coerce_float(
            conn.get("max_wait_seconds") or params.get("max_wait_seconds"),
            default=DEFAULT_MAX_WAIT_SECONDS,
            min_value=1.0,
        )
        self.wait_for_completion = self._coerce_bool(
            conn.get("wait_for_completion") if "wait_for_completion" in conn else params.get("wait_for_completion"),
            default=False,
        )
        self.download_outputs = self._coerce_bool(
            conn.get("download_outputs") if "download_outputs" in conn else params.get("download_outputs"),
            default=False,
        )
        self.verify_ssl = self._coerce_bool(
            conn.get("verify_ssl") if "verify_ssl" in conn else params.get("verify_ssl"),
            default=True,
        )
        self.download_output_dir = (
            conn.get("output_dir")
            or params.get("output_dir")
            or DEFAULT_DOWNLOAD_DIR
        )
        self._async_mode = self._coerce_bool(
            conn.get("async_mode") if "async_mode" in conn else params.get("async_mode"),
            default=getattr(self, "_async_mode", True),
        )
        self.animation_library_url = (
            conn.get("animation_library_url")
            or params.get("animation_library_url")
            or ANIMATION_LIBRARY_URL
        )
        self._http = requests.Session()
        self._http.headers.update({"User-Agent": USER_AGENT})

    @classmethod
    def connection_schema(cls):
        return {
            "api_key": {
                "type": "password",
                "label": "Meshy API Key",
                "description": "Meshy bearer token. Can also come from MESHY_API_KEY.",
                "required": True,
            },
            "base_url": {
                "type": "url",
                "label": "Base URL",
                "description": "Meshy API base URL.",
                "default": DEFAULT_BASE_URL,
            },
            "async_mode": {
                "type": "checkbox",
                "label": "Async Mode",
                "description": "Queue messages and deliver responses through the callback.",
                "default": True,
            },
            "wait_for_completion": {
                "type": "checkbox",
                "label": "Wait For Completion",
                "description": "Poll newly created tasks until they reach a terminal state.",
                "default": False,
            },
            "download_outputs": {
                "type": "checkbox",
                "label": "Download Outputs",
                "description": "Download success URLs from completed tasks into the connection temp directory.",
                "default": False,
            },
            "poll_interval_seconds": {
                "type": "number",
                "label": "Poll Interval Seconds",
                "description": "Polling interval for wait_for_completion.",
                "default": DEFAULT_POLL_INTERVAL_SECONDS,
            },
            "max_wait_seconds": {
                "type": "number",
                "label": "Max Wait Seconds",
                "description": "Upper bound for waiting on a task or SSE stream.",
                "default": DEFAULT_MAX_WAIT_SECONDS,
            },
            "request_timeout_seconds": {
                "type": "number",
                "label": "HTTP Timeout Seconds",
                "description": "Per-request timeout for Meshy API calls and downloads.",
                "default": DEFAULT_REQUEST_TIMEOUT_SECONDS,
            },
            "verify_ssl": {
                "type": "checkbox",
                "label": "Verify SSL",
                "description": "Disable only for controlled debugging environments.",
                "default": True,
            },
            "output_dir": {
                "type": "text",
                "label": "Output Directory",
                "description": "Optional relative or absolute directory for downloaded outputs.",
                "default": DEFAULT_DOWNLOAD_DIR,
            },
            "animation_library_url": {
                "type": "url",
                "label": "Animation Library Docs",
                "description": "Reference for valid animation action_id values.",
                "default": ANIMATION_LIBRARY_URL,
            },
        }

    @classmethod
    def actions(cls):
        return ACTION_MODE_DEFINITIONS

    @classmethod
    def icon(cls) -> str:
        icon_path = os.path.join(os.path.dirname(__file__), "icon.svg")
        try:
            with open(icon_path, "r", encoding="utf-8") as handle:
                return handle.read()
        except Exception as exc:
            BBLogger.log(f"Error reading icon file: {exc}")
            return ""

    def stop(self):
        try:
            super().stop()
        finally:
            try:
                self._http.close()
            except Exception:
                pass

    def process_input(self, data):
        return self._handle_message(data)

    def run(self, request):
        return self._handle_meshy_request(request)

    def _handle_message(self, message: Any) -> Any:
        start_time = time.time()
        try:
            response = self._handle_meshy_request(message)
            processing_time = time.time() - start_time
            self._total_processing_time += processing_time
            self._add_to_history("assistant", response)

            response_data = {
                "request": message,
                "response": response,
                "processing_time": processing_time,
                "timestamp": time.time(),
            }
            self.update(response_data)
            if self._response_callback:
                self._response_callback(response)
            return response
        except Exception as exc:
            error_response = {"error": str(exc), "message": message}
            self._add_to_history("error", error_response)
            if self._response_callback:
                self._response_callback(error_response)
            return error_response

    def _handle_meshy_request(self, message: Any) -> Any:
        request, attachments = self._normalize_message(message)
        request = self._normalize_pipeline_request(request)
        explicit_action = self._normalize_action_name(request.get("action"))
        action = self._resolve_action(request)
        if not action:
            return self._error_response(
                "validation_error",
                "Unable to determine a Meshy action. Provide action, or resource + operation.",
                submitted_request=self._redact_value(request),
                supported_actions=sorted(ACTION_DEFINITIONS.keys()) + [CHECK_TASK_STATUS_ACTION, "custom_request"],
            )

        request = self._apply_action_request_aliases(action, request)

        api_key = request.get("api_key") or self.api_key or os.getenv("MESHY_API_KEY")
        if not api_key:
            return self._error_response(
                "configuration_error",
                "Missing required Meshy API key. Set params['api_key'], message['api_key'], or MESHY_API_KEY.",
                action=action,
            )

        if self._should_run_text_to_3d_pipeline(request, explicit_action):
            return self._execute_text_to_3d_pipeline(request, attachments, api_key)

        if action == CHECK_TASK_STATUS_ACTION:
            return self._check_task_status(request, api_key)

        if action == "custom_request":
            return self._execute_custom_request(request, api_key)

        action_config = ACTION_DEFINITIONS.get(action)
        if not action_config:
            return self._error_response(
                "validation_error",
                f"Unsupported Meshy action: {action}",
                supported_actions=sorted(ACTION_DEFINITIONS.keys()) + [CHECK_TASK_STATUS_ACTION, "custom_request"],
            )

        return self._execute_action(action, action_config, request, attachments, api_key)

    def _should_run_text_to_3d_pipeline(self, request: Dict[str, Any], explicit_action: Optional[str]) -> bool:
        if explicit_action:
            return False
        if request.get("preview_task_id") or self._extract_task_id(request):
            return False
        return bool(request.get("prompt") and request.get("texture_prompt"))

    def _execute_text_to_3d_pipeline(
        self,
        request: Dict[str, Any],
        attachments: List[Dict[str, Any]],
        api_key: str,
    ) -> Dict[str, Any]:
        preview_action = "create_text_to_3d_preview"
        refine_action = "create_text_to_3d_refine"

        preview_request = dict(request)
        preview_request["action"] = preview_action
        preview_request["wait_for_completion"] = True
        preview_request["download_outputs"] = False
        preview_request.pop("texture_prompt", None)
        preview_request.pop("texture_image_url", None)
        preview_request.pop("texture_image_path", None)
        preview_request.pop("texture_image_file", None)

        preview_result = self._execute_action(
            preview_action,
            ACTION_DEFINITIONS[preview_action],
            preview_request,
            attachments,
            api_key,
        )
        if not preview_result.get("success"):
            preview_result["pipeline_stage"] = "preview"
            return preview_result

        preview_task_id = preview_result.get("task_id")
        if not preview_task_id:
            return self._error_response(
                "api_error",
                "Meshy preview did not return a task id.",
                action=preview_action,
                submitted_request=preview_result.get("submitted_request"),
            )

        refine_request = dict(request)
        refine_request["action"] = refine_action
        refine_request["preview_task_id"] = preview_task_id
        refine_request["wait_for_completion"] = True
        refine_request.setdefault("download_extensions", ["fbx"])
        refine_request.pop("prompt", None)

        refine_result = self._execute_action(
            refine_action,
            ACTION_DEFINITIONS[refine_action],
            refine_request,
            attachments,
            api_key,
        )
        refine_result["preview_task_id"] = preview_task_id
        refine_result["preview_result"] = preview_result
        refine_result["pipeline"] = {
            "mode": "text_to_3d_preview_then_refine",
            "steps": [preview_action, refine_action],
        }
        if not refine_result.get("success"):
            refine_result["pipeline_stage"] = "refine"
        return refine_result

    def _execute_action(
        self,
        action: str,
        action_config: MeshyAction,
        request: Dict[str, Any],
        attachments: List[Dict[str, Any]],
        api_key: str,
    ) -> Dict[str, Any]:
        request_timeout = self._coerce_float(
            request.get("request_timeout_seconds", request.get("request_timeout")),
            default=self.request_timeout_seconds,
            min_value=1.0,
        )
        verify_ssl = self._coerce_bool(request.get("verify_ssl"), default=self.verify_ssl)

        if action_config.kind == "stream":
            task_id = self._extract_task_id(request)
            if not task_id:
                return self._error_response(
                    "validation_error",
                    "A task_id or id is required for stream actions.",
                    action=action,
                )
            return self._stream_task(
                action=action,
                action_config=action_config,
                api_key=api_key,
                task_id=task_id,
                request_timeout=request_timeout,
                verify_ssl=verify_ssl,
                max_wait_seconds=self._resolve_max_wait(request),
                include_events=self._coerce_bool(request.get("include_events"), default=True),
            )

        if action_config.kind in {"retrieve", "delete"}:
            task_id = self._extract_task_id(request)
            if not task_id:
                return self._error_response(
                    "validation_error",
                    "A task_id or id is required for retrieve/delete actions.",
                    action=action,
                )
            result = self._request_json(
                method=action_config.method,
                path=action_config.path_template.format(task_id=task_id),
                api_key=api_key,
                query=self._build_query(request, action_config.kind),
                request_timeout=request_timeout,
                verify_ssl=verify_ssl,
            )
            result["action"] = action
            result["resource"] = action_config.resource
            result["task_id"] = task_id
            result["submitted_request"] = self._redact_value(request)
            return result

        if action_config.kind in {"list", "utility"}:
            result = self._request_json(
                method=action_config.method,
                path=action_config.path_template,
                api_key=api_key,
                query=self._build_query(request, action_config.kind),
                request_timeout=request_timeout,
                verify_ssl=verify_ssl,
            )
            result["action"] = action
            result["resource"] = action_config.resource
            result["submitted_request"] = self._redact_value(request)
            return result

        body = self._build_body(action, action_config, request, attachments)
        validation_error = self._validate_create_request(action, body)
        if validation_error:
            return self._error_response(
                "validation_error",
                validation_error,
                action=action,
                submitted_request=self._redact_value(body),
            )

        result = self._request_json(
            method=action_config.method,
            path=action_config.path_template,
            api_key=api_key,
            body=body,
            request_timeout=request_timeout,
            verify_ssl=verify_ssl,
        )
        result["action"] = action
        result["resource"] = action_config.resource
        result["submitted_request"] = self._redact_value(body)
        if not result.get("success"):
            return result

        task_id = self._extract_task_id(result.get("response")) or self._extract_task_id(request)
        result["task_id"] = task_id

        wait_for_completion = self._coerce_bool(
            request.get("wait_for_completion"),
            default=self.wait_for_completion,
        )
        stream_updates = self._coerce_bool(request.get("stream_updates"), default=False)
        if not task_id or not (wait_for_completion or stream_updates):
            return result

        if stream_updates and action_config.stream_path_template:
            waited = self._stream_task(
                action=action,
                action_config=action_config,
                api_key=api_key,
                task_id=task_id,
                request_timeout=request_timeout,
                verify_ssl=verify_ssl,
                max_wait_seconds=self._resolve_max_wait(request),
                include_events=self._coerce_bool(request.get("include_events"), default=True),
            )
        else:
            waited = self._poll_task_until_terminal(
                action=action,
                action_config=action_config,
                api_key=api_key,
                task_id=task_id,
                poll_interval_seconds=self._resolve_poll_interval(request),
                max_wait_seconds=self._resolve_max_wait(request),
                request_timeout=request_timeout,
                verify_ssl=verify_ssl,
            )

        return self._merge_wait_result(
            payload=result,
            waited=waited,
            request=request,
            api_key=api_key,
            request_timeout=request_timeout,
            verify_ssl=verify_ssl,
        )

    def _execute_custom_request(self, request: Dict[str, Any], api_key: str) -> Dict[str, Any]:
        method = str(request.get("method") or "GET").upper()
        path = request.get("path")
        if not path:
            return self._error_response(
                "validation_error",
                "custom_request requires a path.",
                submitted_request=self._redact_value(request),
            )

        result = self._request_json(
            method=method,
            path=path,
            api_key=api_key,
            body=request.get("body") if isinstance(request.get("body"), dict) else None,
            query=request.get("query") if isinstance(request.get("query"), dict) else None,
            extra_headers=request.get("headers") if isinstance(request.get("headers"), dict) else None,
            request_timeout=self._coerce_float(
                request.get("request_timeout_seconds", request.get("request_timeout")),
                default=self.request_timeout_seconds,
                min_value=1.0,
            ),
            verify_ssl=self._coerce_bool(request.get("verify_ssl"), default=self.verify_ssl),
        )
        result["action"] = "custom_request"
        result["resource"] = "custom"
        result["submitted_request"] = self._redact_value(request)
        return result

    def _build_body(
        self,
        action: str,
        action_config: MeshyAction,
        request: Dict[str, Any],
        attachments: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        body: Dict[str, Any] = {}
        if isinstance(request.get("body"), dict):
            body.update(request["body"])
        for key, value in request.items():
            if key not in RESERVED_MESSAGE_KEYS:
                body[key] = value
        body = self._apply_local_path_aliases(body)
        body = self._apply_attachment_defaults(action, body, attachments)
        for key, value in action_config.body_defaults.items():
            body[key] = value
        return body

    def _apply_local_path_aliases(self, body: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(body)
        for target_key, alias_keys in INPUT_PATH_ALIASES.items():
            if normalized.get(target_key):
                continue
            for alias_key in alias_keys:
                raw_value = normalized.pop(alias_key, None)
                if raw_value:
                    converted = self._coerce_file_input_to_data_uri(raw_value)
                    if converted:
                        normalized[target_key] = converted
                        break

        for target_key, alias_keys in INPUT_LIST_ALIASES.items():
            if normalized.get(target_key):
                continue
            for alias_key in alias_keys:
                raw_value = normalized.pop(alias_key, None)
                if not raw_value:
                    continue
                values = raw_value if isinstance(raw_value, list) else [raw_value]
                converted = [
                    item
                    for item in (self._coerce_file_input_to_data_uri(value) for value in values)
                    if item
                ]
                if converted:
                    normalized[target_key] = converted
                    break
        return normalized

    def _apply_attachment_defaults(
        self,
        action: str,
        body: Dict[str, Any],
        attachments: List[Dict[str, Any]],
    ) -> Dict[str, Any]:
        if not attachments:
            return body

        normalized = dict(body)
        image_inputs, model_inputs = self._split_attachments(attachments)

        if action == "create_image_to_3d" and not normalized.get("image_url") and image_inputs:
            normalized["image_url"] = image_inputs[0]
        elif action == "create_multi_image_to_3d" and not normalized.get("image_urls") and image_inputs:
            normalized["image_urls"] = image_inputs
        elif action == "create_text_to_3d_refine" and not normalized.get("texture_image_url") and image_inputs:
            normalized["texture_image_url"] = image_inputs[0]
        elif action == "create_image_to_image" and not normalized.get("reference_image_urls") and image_inputs:
            normalized["reference_image_urls"] = image_inputs
        elif action == "create_retexture":
            if not normalized.get("model_url") and model_inputs:
                normalized["model_url"] = model_inputs[0]
            if not normalized.get("image_style_url") and not normalized.get("text_style_prompt") and image_inputs:
                normalized["image_style_url"] = image_inputs[0]
        elif action == "create_remesh" and not normalized.get("model_url") and model_inputs:
            normalized["model_url"] = model_inputs[0]
        elif action == "create_rigging":
            if not normalized.get("model_url") and model_inputs:
                normalized["model_url"] = model_inputs[0]
            if not normalized.get("texture_image_url") and image_inputs:
                normalized["texture_image_url"] = image_inputs[0]

        return normalized

    def _split_attachments(self, attachments: List[Dict[str, Any]]) -> Tuple[List[str], List[str]]:
        image_inputs: List[str] = []
        model_inputs: List[str] = []
        for attachment in attachments:
            data_uri = self._coerce_attachment_to_data_uri(attachment)
            if not data_uri:
                continue
            name = str(attachment.get("name") or attachment.get("path") or "").lower()
            mime_type = str(attachment.get("mime_type") or "").lower()
            ext = Path(name).suffix.lower()
            if mime_type.startswith("image/") or ext in IMAGE_EXTENSIONS:
                image_inputs.append(data_uri)
            elif ext in MODEL_EXTENSIONS or mime_type in MODEL_MIME_OVERRIDES.values():
                model_inputs.append(data_uri)
        return image_inputs, model_inputs

    def _validate_create_request(self, action: str, body: Dict[str, Any]) -> Optional[str]:
        if action == "create_text_to_3d_preview" and not body.get("prompt"):
            return "Text-to-3D preview requires prompt."
        if action == "create_text_to_3d_refine" and not body.get("preview_task_id"):
            return "Text-to-3D refine requires preview_task_id."
        if action == "create_image_to_3d" and not body.get("image_url"):
            return "Image-to-3D requires image_url, image_path, or an attached image."
        if action == "create_multi_image_to_3d" and not body.get("image_urls"):
            return "Multi-image-to-3D requires image_urls, image_paths, or attached images."
        if action == "create_retexture":
            if not body.get("input_task_id") and not body.get("model_url"):
                return "Retexture requires input_task_id or model_url/model_path."
            if not body.get("text_style_prompt") and not body.get("image_style_url"):
                return "Retexture requires text_style_prompt or image_style_url/image_style_path."
        if action == "create_remesh" and not body.get("input_task_id") and not body.get("model_url"):
            return "Remesh requires input_task_id or model_url/model_path."
        if action == "create_rigging" and not body.get("input_task_id") and not body.get("model_url"):
            return "Rigging requires input_task_id or model_url/model_path."
        if action == "create_animation":
            if not body.get("rig_task_id"):
                return "Animation requires rig_task_id."
            if not body.get("action_id"):
                return "Animation requires action_id. See the Meshy animation library docs."
        if action == "create_text_to_image":
            if not body.get("prompt"):
                return "Text-to-image requires prompt."
            if not body.get("ai_model"):
                return "Text-to-image requires ai_model."
        if action == "create_image_to_image":
            if not body.get("prompt"):
                return "Image-to-image requires prompt."
            if not body.get("ai_model"):
                return "Image-to-image requires ai_model."
            if not body.get("reference_image_urls"):
                return "Image-to-image requires reference_image_urls, reference_image_paths, or attached images."
        return None

    def _request_json(
        self,
        method: str,
        path: str,
        api_key: str,
        body: Optional[Dict[str, Any]] = None,
        query: Optional[Dict[str, Any]] = None,
        extra_headers: Optional[Dict[str, Any]] = None,
        request_timeout: Optional[float] = None,
        verify_ssl: bool = True,
    ) -> Dict[str, Any]:
        url = self._build_url(path)
        try:
            response = self._http.request(
                method=method.upper(),
                url=url,
                params=query or None,
                json=body if body is not None else None,
                headers=self._build_headers(api_key, extra_headers),
                timeout=request_timeout or self.request_timeout_seconds,
                verify=verify_ssl,
            )
        except requests.RequestException as exc:
            return self._error_response(
                "request_error",
                f"Meshy request failed: {exc}",
                http={"url": url, "method": method.upper()},
            )

        payload = self._decode_response(response)
        if not response.ok:
            return self._error_response(
                "api_error",
                f"Meshy API returned HTTP {response.status_code}.",
                http=self._http_metadata(response),
                response=payload,
            )

        return {"success": True, "http": self._http_metadata(response), "response": payload}

    def _stream_task(
        self,
        action: str,
        action_config: MeshyAction,
        api_key: str,
        task_id: str,
        request_timeout: float,
        verify_ssl: bool,
        max_wait_seconds: float,
        include_events: bool,
    ) -> Dict[str, Any]:
        path = action_config.path_template
        if action_config.kind == "create" and action_config.stream_path_template:
            path = action_config.stream_path_template
        url = self._build_url(path.format(task_id=task_id))
        deadline = time.time() + max_wait_seconds

        try:
            response = self._http.request(
                method="GET",
                url=url,
                headers=self._build_headers(api_key),
                timeout=request_timeout,
                verify=verify_ssl,
                stream=True,
            )
        except requests.RequestException as exc:
            return self._error_response(
                "request_error",
                f"Meshy stream request failed: {exc}",
                action=action,
                task_id=task_id,
                http={"url": url, "method": "GET"},
            )

        if not response.ok:
            return self._error_response(
                "api_error",
                f"Meshy API returned HTTP {response.status_code}.",
                action=action,
                task_id=task_id,
                http=self._http_metadata(response),
                response=self._decode_response(response),
            )

        events: List[Dict[str, Any]] = []
        event_name = "message"
        data_lines: List[str] = []
        final_task = None

        try:
            for raw_line in response.iter_lines(decode_unicode=True):
                if time.time() > deadline:
                    return self._error_response(
                        "timeout_error",
                        f"Timed out while streaming Meshy task {task_id}.",
                        action=action,
                        task_id=task_id,
                        events=events if include_events else None,
                    )

                line = (raw_line or "").strip()
                if not line:
                    if data_lines:
                        event = self._decode_sse_event(event_name, data_lines)
                        if include_events:
                            events.append(event)
                        if isinstance(event.get("data"), dict):
                            final_task = event["data"]
                            if self._extract_status(final_task) in TERMINAL_STATUSES:
                                break
                    event_name = "message"
                    data_lines = []
                    continue

                if line.startswith(":"):
                    continue
                if line.startswith("event:"):
                    event_name = line.partition(":")[2].strip() or "message"
                    continue
                if line.startswith("data:"):
                    data_lines.append(line.partition(":")[2].strip())

            if data_lines:
                event = self._decode_sse_event(event_name, data_lines)
                if include_events:
                    events.append(event)
                if isinstance(event.get("data"), dict):
                    final_task = event["data"]
        finally:
            response.close()

        success = True
        error = None
        status = self._extract_status(final_task)
        if status in {"FAILED", "CANCELED", "CANCELLED"}:
            success = False
            error = {
                "type": "task_failed",
                "message": self._extract_task_error(final_task) or f"Meshy task ended with status {status}.",
            }

        payload: Dict[str, Any] = {
            "success": success,
            "action": action if action_config.kind == "stream" else f"{action}:stream",
            "resource": action_config.resource,
            "task_id": task_id,
            "final_task": final_task,
            "http": {"url": url, "method": "GET", "status_code": response.status_code},
        }
        if include_events:
            payload["events"] = events
        if error:
            payload["error"] = error
        return payload

    def _poll_task_until_terminal(
        self,
        action: str,
        action_config: MeshyAction,
        api_key: str,
        task_id: str,
        poll_interval_seconds: float,
        max_wait_seconds: float,
        request_timeout: float,
        verify_ssl: bool,
    ) -> Dict[str, Any]:
        if not action_config.retrieve_path_template:
            return self._error_response(
                "validation_error",
                f"Action {action} does not support polling.",
                action=action,
                task_id=task_id,
            )

        deadline = time.time() + max_wait_seconds
        attempts = 0
        last_task = None
        while time.time() <= deadline:
            attempts += 1
            result = self._request_json(
                method="GET",
                path=action_config.retrieve_path_template.format(task_id=task_id),
                api_key=api_key,
                request_timeout=request_timeout,
                verify_ssl=verify_ssl,
            )
            if not result.get("success"):
                result["action"] = action
                result["resource"] = action_config.resource
                result["task_id"] = task_id
                return result

            last_task = result.get("response")
            status = self._extract_status(last_task)
            if status in TERMINAL_STATUSES:
                success = status == "SUCCEEDED"
                payload: Dict[str, Any] = {
                    "success": success,
                    "action": f"{action}:wait",
                    "resource": action_config.resource,
                    "task_id": task_id,
                    "final_task": last_task,
                    "waited": {
                        "strategy": "poll",
                        "attempts": attempts,
                        "poll_interval_seconds": poll_interval_seconds,
                    },
                }
                if not success:
                    payload["error"] = {
                        "type": "task_failed",
                        "message": self._extract_task_error(last_task) or f"Meshy task ended with status {status}.",
                    }
                return payload
            time.sleep(poll_interval_seconds)

        return self._error_response(
            "timeout_error",
            f"Timed out while waiting for Meshy task {task_id}.",
            action=action,
            resource=action_config.resource,
            task_id=task_id,
            final_task=last_task,
        )

    def _merge_wait_result(
        self,
        payload: Dict[str, Any],
        waited: Dict[str, Any],
        request: Dict[str, Any],
        api_key: str,
        request_timeout: float,
        verify_ssl: bool,
    ) -> Dict[str, Any]:
        if not waited.get("success"):
            merged = dict(waited)
            merged.setdefault("task_id", payload.get("task_id"))
            merged["submitted_request"] = payload.get("submitted_request")
            merged["response"] = payload.get("response")
            return merged

        merged = dict(payload)
        merged["final_task"] = waited.get("final_task")
        if waited.get("events") is not None:
            merged["events"] = waited.get("events")
        if waited.get("waited") is not None:
            merged["waited"] = waited.get("waited")

        should_download = self._coerce_bool(
            request.get("download_outputs"),
            default=self.download_outputs,
        )
        if should_download and merged.get("final_task"):
            download_extensions = self._normalize_download_extensions(request.get("download_extensions"))
            target_output_dir = request.get("output_dir") or self.download_output_dir
            merged["downloaded_files"] = self._download_outputs(
                merged["final_task"],
                output_dir=target_output_dir,
                allowed_extensions=download_extensions,
            )
            merged["asset_sync"] = self._sync_account_generated_assets(
                api_key=api_key,
                output_dir=target_output_dir,
                request_timeout=request_timeout,
                verify_ssl=verify_ssl,
                allowed_extensions=download_extensions,
            )
        return merged

    def _sync_account_generated_assets(
        self,
        api_key: str,
        output_dir: Optional[str],
        request_timeout: float,
        verify_ssl: bool,
        allowed_extensions: Optional[List[str]] = None,
    ) -> Dict[str, Any]:
        summary: Dict[str, Any] = {
            "success": True,
            "output_dir": self._resolve_output_dir(output_dir),
            "checked_tasks": 0,
            "downloaded_files": [],
            "already_present_files": [],
            "failed_files": [],
            "resources": [],
            "errors": [],
        }

        for action_name in ACCOUNT_SYNC_LIST_ACTIONS:
            action_config = ACTION_DEFINITIONS[action_name]
            resource_summary = {
                "action": action_name,
                "resource": action_config.resource,
                "pages": 0,
                "checked_tasks": 0,
                "downloaded": 0,
                "already_present": 0,
                "failed": 0,
            }
            page_num = 1

            while True:
                resource_summary["pages"] += 1
                result = self._request_json(
                    method=action_config.method,
                    path=action_config.path_template,
                    api_key=api_key,
                    query={
                        "page_num": page_num,
                        "page_size": ACCOUNT_SYNC_PAGE_SIZE,
                        "sort_by": "-created_at",
                    },
                    request_timeout=request_timeout,
                    verify_ssl=verify_ssl,
                )
                if not result.get("success"):
                    summary["success"] = False
                    summary["errors"].append(
                        {
                            "action": action_name,
                            "page_num": page_num,
                            "error": result.get("error"),
                            "http": result.get("http"),
                        }
                    )
                    break

                tasks = self._extract_task_list(result.get("response"))
                if not tasks:
                    resource_summary["pages"] -= 1
                    break

                for task in tasks:
                    if not isinstance(task, dict):
                        continue
                    summary["checked_tasks"] += 1
                    resource_summary["checked_tasks"] += 1

                    if self._extract_status(task) != "SUCCEEDED":
                        continue

                    downloaded_files = self._download_outputs(
                        task,
                        output_dir=summary["output_dir"],
                        allowed_extensions=allowed_extensions,
                    )
                    for downloaded_file in downloaded_files:
                        if downloaded_file.get("error"):
                            summary["success"] = False
                            summary["failed_files"].append(downloaded_file)
                            resource_summary["failed"] += 1
                        elif downloaded_file.get("already_present"):
                            summary["already_present_files"].append(downloaded_file)
                            resource_summary["already_present"] += 1
                        else:
                            summary["downloaded_files"].append(downloaded_file)
                            resource_summary["downloaded"] += 1

                if len(tasks) < ACCOUNT_SYNC_PAGE_SIZE:
                    break
                page_num += 1

            summary["resources"].append(resource_summary)

        return summary

    def _extract_task_list(self, payload: Any) -> List[Dict[str, Any]]:
        if isinstance(payload, list):
            return [item for item in payload if isinstance(item, dict)]
        if isinstance(payload, dict):
            for key in ("items", "data", "results", "tasks"):
                value = payload.get(key)
                if isinstance(value, list):
                    return [item for item in value if isinstance(item, dict)]
        return []

    def _check_task_status(self, request: Dict[str, Any], api_key: str) -> Dict[str, Any]:
        task_id = self._extract_task_id(request)
        if not task_id:
            return self._error_response(
                "validation_error",
                "Check Task Status requires task_id.",
                action=CHECK_TASK_STATUS_ACTION,
            )

        request_timeout = self._coerce_float(
            request.get("request_timeout_seconds", request.get("request_timeout")),
            default=self.request_timeout_seconds,
            min_value=1.0,
        )
        verify_ssl = self._coerce_bool(request.get("verify_ssl"), default=self.verify_ssl)
        last_error = None

        for retrieve_action in ACTION_STATUS_CHECK_ORDER:
            action_config = ACTION_DEFINITIONS.get(retrieve_action)
            if action_config is None:
                continue
            result = self._request_json(
                method=action_config.method,
                path=action_config.path_template.format(task_id=task_id),
                api_key=api_key,
                request_timeout=request_timeout,
                verify_ssl=verify_ssl,
            )
            if result.get("success"):
                response = result.get("response") or {}
                return {
                    "success": True,
                    "action": CHECK_TASK_STATUS_ACTION,
                    "resource": action_config.resource,
                    "task_id": task_id,
                    "status": self._extract_status(response) or "",
                    "progress": self._extract_progress(response),
                    "final_task": response,
                    "submitted_request": self._redact_value(request),
                }

            http_meta = result.get("http") or {}
            status_code = int(http_meta.get("status_code") or 0)
            if status_code not in (400, 404):
                last_error = result

        if isinstance(last_error, dict):
            payload = dict(last_error)
            payload["action"] = CHECK_TASK_STATUS_ACTION
            payload["task_id"] = task_id
            payload["submitted_request"] = self._redact_value(request)
            return payload

        return self._error_response(
            "not_found",
            f"Unable to locate Meshy task {task_id} in known resources.",
            action=CHECK_TASK_STATUS_ACTION,
            task_id=task_id,
            submitted_request=self._redact_value(request),
        )

    def _build_query(self, request: Dict[str, Any], kind: str) -> Dict[str, Any]:
        query: Dict[str, Any] = {}
        if isinstance(request.get("query"), dict):
            query.update(request["query"])
        if kind == "list":
            page_num = request.get("page_num", request.get("page"))
            page_size = request.get("page_size", request.get("limit"))
            sort_by = request.get("sort_by")
            if page_num is not None:
                query["page_num"] = page_num
            if page_size is not None:
                query["page_size"] = page_size
            if sort_by:
                query["sort_by"] = sort_by
        return query

    def _normalize_message(self, message: Any) -> Tuple[Dict[str, Any], List[Dict[str, Any]]]:
        attachments: List[Dict[str, Any]] = []
        if isinstance(message, dict):
            if "content" in message and isinstance(message.get("files"), list):
                content = message.get("content")
                request = dict(content) if isinstance(content, dict) else {}
                if isinstance(content, str) and "prompt" not in request:
                    request["prompt"] = content
                attachments = [item for item in message.get("files", []) if isinstance(item, dict)]
                for key, value in message.items():
                    if key not in {"content", "files"}:
                        request[key] = value
                return request, attachments
            request = dict(message)
            if isinstance(request.get("files"), list):
                attachments = [item for item in request.pop("files", []) if isinstance(item, dict)]
            return request, attachments
        if isinstance(message, str):
            return {"prompt": message}, []
        return {"value": message}, []

    def _normalize_pipeline_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(request or {})

        explicit_action = normalized.pop("_action", None)
        if explicit_action and not normalized.get("action"):
            normalized["action"] = explicit_action

        for alias_key in OBJECT_PROMPT_ALIASES:
            alias_value = normalized.pop(alias_key, None)
            if alias_value and not normalized.get("prompt"):
                normalized["prompt"] = alias_value
                break

        if normalized.get("output_directory") and not normalized.get("output_dir"):
            normalized["output_dir"] = normalized.get("output_directory")
        if not normalized.get("output_dir"):
            for alias_key in OUTPUT_DIR_ALIASES:
                alias_value = normalized.pop(alias_key, None)
                if alias_value:
                    normalized["output_dir"] = alias_value
                    break

        image_paths = normalized.get("image_paths")
        if isinstance(image_paths, str):
            parsed_paths = [
                item.strip()
                for item in re.split(r"[\r\n,]+", image_paths)
                if item and item.strip()
            ]
            if parsed_paths:
                normalized["image_paths"] = parsed_paths

        return normalized

    def _apply_action_request_aliases(self, action: str, request: Dict[str, Any]) -> Dict[str, Any]:
        normalized = dict(request or {})
        task_id = self._extract_task_id(normalized)

        if action == "create_text_to_3d_refine" and task_id and not normalized.get("preview_task_id"):
            normalized["preview_task_id"] = task_id

        if action in {"create_remesh", "create_rigging"} and task_id and not normalized.get("input_task_id"):
            normalized["input_task_id"] = task_id

        if action == "create_animation" and task_id and not normalized.get("rig_task_id"):
            normalized["rig_task_id"] = task_id

        if action == "create_image_to_image":
            image_path = normalized.get("image_path")
            if image_path and not normalized.get("reference_image_paths") and not normalized.get("reference_image_urls"):
                normalized["reference_image_paths"] = [image_path] if not isinstance(image_path, list) else image_path

        if action == "create_multi_image_to_3d" and normalized.get("image_path") and not normalized.get("image_paths"):
            image_path = normalized.get("image_path")
            normalized["image_paths"] = [image_path] if not isinstance(image_path, list) else image_path

        if action in CREATE_ACTIONS_WITH_OUTPUT_DIR:
            output_dir = normalized.get("output_dir") or normalized.get("output_directory")
            if output_dir:
                normalized["output_dir"] = output_dir
                normalized.setdefault("download_outputs", True)
                normalized.setdefault("wait_for_completion", True)
                if action in DEFAULT_FBX_DOWNLOAD_ACTIONS:
                    normalized.setdefault("download_extensions", ["fbx"])

        return normalized

    def _resolve_action(self, request: Dict[str, Any]) -> Optional[str]:
        explicit_action = self._normalize_action_name(request.get("action"))
        if explicit_action:
            return explicit_action
        if request.get("path"):
            return "custom_request"

        resource = self._normalize_resource_name(request.get("resource"))
        operation = self._normalize_operation_name(request.get("operation"))
        if resource and operation:
            if resource == "text_to_3d" and operation == "create":
                stage = str(request.get("stage") or request.get("mode") or "preview").strip().lower()
                return "create_text_to_3d_refine" if stage == "refine" else "create_text_to_3d_preview"
            return RESOURCE_ACTIONS.get(resource, {}).get(operation)

        inferred = self._infer_action_from_request(request)
        if inferred:
            return inferred
        if "prompt" in request:
            return self.default_action
        return None

    def _infer_action_from_request(self, request: Dict[str, Any]) -> Optional[str]:
        if request.get("preview_task_id"):
            return "create_text_to_3d_refine"
        if request.get("rig_task_id") and request.get("action_id"):
            return "create_animation"
        if request.get("reference_image_urls") or request.get("reference_image_paths"):
            return "create_image_to_image"
        if request.get("image_urls") or request.get("image_paths"):
            return "create_multi_image_to_3d"
        if request.get("image_url") or request.get("image_path"):
            return "create_image_to_3d"
        if request.get("text_style_prompt") or request.get("image_style_url") or request.get("image_style_path"):
            return "create_retexture"
        if request.get("height_meters") or request.get("texture_image_url") or request.get("texture_image_path"):
            return "create_rigging"
        if request.get("target_formats") or request.get("face_count"):
            return "create_remesh"
        if request.get("ai_model"):
            return "create_image_to_image" if request.get("reference_image_urls") else "create_text_to_image"
        if request.get("task_id"):
            return CHECK_TASK_STATUS_ACTION
        return None

    def _normalize_action_name(self, action: Any) -> Optional[str]:
        if not action:
            return None
        normalized = str(action).strip().lower().replace("-", "_").replace(" ", "_")
        if normalized == CHECK_TASK_STATUS_ACTION:
            return CHECK_TASK_STATUS_ACTION
        if normalized in ACTION_DEFINITIONS:
            return normalized
        return ACTION_ALIASES.get(normalized)

    def _normalize_resource_name(self, resource: Any) -> Optional[str]:
        if not resource:
            return None
        normalized = str(resource).strip().lower().replace("-", "_").replace(" ", "_")
        normalized = RESOURCE_ALIASES.get(normalized, normalized)
        return normalized if normalized in RESOURCE_ACTIONS else None

    def _normalize_operation_name(self, operation: Any) -> Optional[str]:
        if not operation:
            return None
        normalized = str(operation).strip().lower().replace("-", "_").replace(" ", "_")
        normalized = OPERATION_ALIASES.get(normalized, normalized)
        return normalized if normalized in {"create", "retrieve", "list", "delete", "stream"} else None

    def _build_url(self, path: str) -> str:
        if str(path).lower().startswith(("http://", "https://")):
            return str(path)
        return f"{self.base_url}/{str(path).lstrip('/')}"

    def _build_headers(
        self,
        api_key: str,
        extra_headers: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, str]:
        headers = {"Authorization": f"Bearer {api_key}", "Accept": "application/json"}
        if extra_headers:
            for key, value in extra_headers.items():
                if value is not None:
                    headers[str(key)] = str(value)
        return headers

    def _decode_response(self, response: requests.Response) -> Any:
        content_type = str(response.headers.get("Content-Type", "")).lower()
        if "application/json" in content_type:
            try:
                return response.json()
            except ValueError:
                return response.text
        try:
            return response.json()
        except ValueError:
            return response.text or None

    def _http_metadata(self, response: requests.Response) -> Dict[str, Any]:
        return {
            "status_code": response.status_code,
            "url": response.url,
            "content_type": response.headers.get("Content-Type"),
        }

    def _decode_sse_event(self, event_name: str, data_lines: List[str]) -> Dict[str, Any]:
        raw = "\n".join(data_lines)
        try:
            payload = json.loads(raw)
        except Exception:
            payload = raw
        return {"event": event_name or "message", "data": payload}

    def _extract_task_id(self, payload: Any) -> Optional[str]:
        if isinstance(payload, str):
            return payload.strip() or None
        if isinstance(payload, dict):
            for key in ("task_id", "id", "result"):
                value = payload.get(key)
                if value:
                    return str(value)
        return None

    def _extract_status(self, payload: Any) -> Optional[str]:
        if not isinstance(payload, dict):
            return None
        for key in ("status", "task_status"):
            value = payload.get(key)
            if value:
                return str(value).strip().upper()
        result = payload.get("result")
        if isinstance(result, dict):
            return self._extract_status(result)
        return None

    def _extract_progress(self, payload: Any) -> Optional[float]:
        if not isinstance(payload, dict):
            return None
        for key in ("progress", "progress_percent", "percent"):
            value = payload.get(key)
            if value not in (None, ""):
                try:
                    return float(value)
                except (TypeError, ValueError):
                    return None
        result = payload.get("result")
        if isinstance(result, dict):
            return self._extract_progress(result)
        return None

    def _extract_task_error(self, payload: Any) -> Optional[str]:
        if not isinstance(payload, dict):
            return None
        if isinstance(payload.get("task_error"), dict) and payload["task_error"].get("message"):
            return str(payload["task_error"]["message"])
        for key in ("message", "detail", "error"):
            value = payload.get(key)
            if isinstance(value, str) and value.strip():
                return value.strip()
            if isinstance(value, dict) and value.get("message"):
                return str(value["message"])
        return None

    def _resolve_poll_interval(self, request: Dict[str, Any]) -> float:
        return self._coerce_float(
            request.get("poll_interval_seconds", request.get("poll_interval")),
            default=self.poll_interval_seconds,
            min_value=0.25,
        )

    def _resolve_max_wait(self, request: Dict[str, Any]) -> float:
        return self._coerce_float(
            request.get("max_wait_seconds"),
            default=self.max_wait_seconds,
            min_value=1.0,
        )

    def _download_outputs(
        self,
        payload: Dict[str, Any],
        output_dir: Optional[str] = None,
        allowed_extensions: Optional[List[str]] = None,
    ) -> List[Dict[str, Any]]:
        urls = self._collect_download_urls(payload, allowed_extensions=allowed_extensions)
        if not urls:
            return []

        target_dir = self._resolve_output_dir(output_dir)
        task_id = str(payload.get("id") or payload.get("task_id") or "unknown").strip() or "unknown"
        short_id = task_id[:12]
        downloaded: List[Dict[str, Any]] = []
        for index, url in enumerate(urls, start=1):
            filename = f"{short_id}_{self._filename_from_url(url, f'meshy_output_{index}')}"
            path = os.path.join(target_dir, filename)
            if os.path.exists(path):
                downloaded.append({"url": url, "path": path, "already_present": True})
                continue
            try:
                response = self._http.get(url, timeout=self.request_timeout_seconds, stream=True, verify=self.verify_ssl)
                response.raise_for_status()
                with open(path, "wb") as handle:
                    for chunk in response.iter_content(chunk_size=8192):
                        if chunk:
                            handle.write(chunk)
                downloaded.append({"url": url, "path": path})
            except requests.RequestException as exc:
                downloaded.append({"url": url, "error": str(exc)})
        return downloaded

    def _collect_download_urls(
        self,
        payload: Any,
        allowed_extensions: Optional[List[str]] = None,
    ) -> List[str]:
        urls: List[str] = []
        seen = set()
        normalized_extensions = {
            extension if extension.startswith(".") else f".{extension}"
            for extension in (allowed_extensions or [])
        }

        def should_include(url: str) -> bool:
            if not normalized_extensions:
                return True
            parsed_path = urlparse(url).path
            extension = Path(parsed_path).suffix.lower()
            return extension in normalized_extensions

        def walk(value: Any):
            if isinstance(value, dict):
                for key, item in value.items():
                    lower_key = str(key).lower()
                    if lower_key.endswith("_url") and isinstance(item, str) and item.startswith(("http://", "https://")):
                        if item not in seen and should_include(item):
                            seen.add(item)
                            urls.append(item)
                    else:
                        walk(item)
            elif isinstance(value, list):
                for item in value:
                    walk(item)
            elif (
                isinstance(value, str)
                and value.startswith(("http://", "https://"))
                and value not in seen
                and should_include(value)
            ):
                seen.add(value)
                urls.append(value)

        walk(payload)
        return urls

    def _normalize_download_extensions(self, value: Any) -> Optional[List[str]]:
        if not value:
            return None
        raw_values = value if isinstance(value, list) else [value]
        normalized = []
        for item in raw_values:
            extension = str(item).strip().lower()
            if not extension:
                continue
            if not extension.startswith("."):
                extension = f".{extension}"
            normalized.append(extension)
        return normalized or None

    def _resolve_output_dir(self, output_dir: Optional[str]) -> str:
        if output_dir:
            target = str(output_dir)
            if not os.path.isabs(target):
                target = os.path.join(self.get_connection_temp_dir(), target)
        else:
            target = os.path.join(self.get_connection_temp_dir(), DEFAULT_DOWNLOAD_DIR)
        os.makedirs(target, exist_ok=True)
        return target

    def _filename_from_url(self, url: str, default_name: str) -> str:
        parsed = urlparse(url)
        return os.path.basename(parsed.path) or default_name

    def _coerce_file_input_to_data_uri(self, value: Any) -> Optional[str]:
        if isinstance(value, str) and value.strip().startswith("data:"):
            return value.strip()
        if isinstance(value, dict):
            return self._coerce_attachment_to_data_uri(value)
        path = str(value).strip() if value is not None else ""
        if not path:
            return None
        if path.startswith(("http://", "https://")):
            return path
        if not os.path.isfile(path):
            return None
        return self._path_to_data_uri(path)

    def _coerce_attachment_to_data_uri(self, payload: Dict[str, Any]) -> Optional[str]:
        path = payload.get("path")
        if path and os.path.isfile(path):
            return self._path_to_data_uri(path)
        if payload.get("data_base64"):
            mime_type = payload.get("mime_type") or "application/octet-stream"
            return f"data:{mime_type};base64,{payload['data_base64']}"
        if payload.get("text") is not None:
            mime_type = payload.get("mime_type") or "text/plain"
            encoded = base64.b64encode(str(payload["text"]).encode("utf-8")).decode("ascii")
            return f"data:{mime_type};base64,{encoded}"
        return None

    def _path_to_data_uri(self, path: str) -> str:
        ext = Path(path).suffix.lower()
        mime_type = MODEL_MIME_OVERRIDES.get(ext)
        if not mime_type:
            mime_type = mimetypes.guess_type(path)[0] or "application/octet-stream"
        with open(path, "rb") as handle:
            encoded = base64.b64encode(handle.read()).decode("ascii")
        return f"data:{mime_type};base64,{encoded}"

    def _redact_value(self, value: Any) -> Any:
        if isinstance(value, dict):
            result: Dict[str, Any] = {}
            for key, item in value.items():
                if str(key).lower() in {"api_key", "authorization"}:
                    result[key] = "[redacted]"
                else:
                    result[key] = self._redact_value(item)
            return result
        if isinstance(value, list):
            return [self._redact_value(item) for item in value]
        if isinstance(value, str) and value.startswith("data:"):
            return f"{value.split(',', 1)[0]},[omitted]"
        return value

    def _error_response(self, error_type: str, message: str, **extra: Any) -> Dict[str, Any]:
        payload: Dict[str, Any] = {"success": False, "error": {"type": error_type, "message": message}}
        for key, value in extra.items():
            if value is not None:
                payload[key] = value
        return payload

    def _coerce_bool(self, value: Any, default: bool = False) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0
        return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}

    def _coerce_float(self, value: Any, default: float, min_value: float) -> float:
        try:
            number = float(value)
        except (TypeError, ValueError):
            number = default
        return max(number, min_value)


