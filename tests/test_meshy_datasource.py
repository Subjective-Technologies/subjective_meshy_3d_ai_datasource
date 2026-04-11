import json
import sys
import types
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

logger_package = types.ModuleType("brainboost_data_source_logger_package")
logger_module = types.ModuleType("brainboost_data_source_logger_package.BBLogger")


class StubBBLogger:
    @staticmethod
    def log(*args, **kwargs):
        return None


logger_module.BBLogger = StubBBLogger
logger_package.BBLogger = logger_module
sys.modules.setdefault("brainboost_data_source_logger_package", logger_package)
sys.modules.setdefault("brainboost_data_source_logger_package.BBLogger", logger_module)

config_package = types.ModuleType("brainboost_configuration_package")
config_module = types.ModuleType("brainboost_configuration_package.BBConfig")


class StubBBConfig:
    @staticmethod
    def get(key):
        return None


config_module.BBConfig = StubBBConfig
config_package.BBConfig = config_module
sys.modules.setdefault("brainboost_configuration_package", config_package)
sys.modules.setdefault("brainboost_configuration_package.BBConfig", config_module)

import SubjectiveMeshy3dAiDataSource as meshy_module
from SubjectiveMeshy3dAiDataSource import SubjectiveMeshy3dAiDataSource


class FakeResponse:
    def __init__(
        self,
        status_code=200,
        json_data=None,
        text=None,
        headers=None,
        url="https://api.meshy.ai/test",
        lines=None,
    ):
        self.status_code = status_code
        self._json_data = json_data
        self._text = text
        self.headers = headers or {"Content-Type": "application/json"}
        self.url = url
        self.ok = 200 <= status_code < 300
        self._lines = lines or []

    def json(self):
        if self._json_data is None:
            raise ValueError("No JSON body")
        return self._json_data

    @property
    def text(self):
        if self._text is not None:
            return self._text
        if self._json_data is not None:
            return json.dumps(self._json_data)
        return ""

    def iter_lines(self, decode_unicode=False):
        for line in self._lines:
            yield line

    def iter_content(self, chunk_size=8192):
        yield b"mesh"

    def close(self):
        return None

    def raise_for_status(self):
        if not self.ok:
            raise RuntimeError(f"HTTP {self.status_code}")


class Subscriber:
    def __init__(self):
        self.events = []

    def notify(self, data):
        self.events.append(data)


@pytest.fixture
def datasource_factory(tmp_path):
    def factory(config=None, **connection):
        defaults = {
            "api_key": "test-meshy-key",
            "async_mode": False,
        }
        defaults.update(connection)
        resolved_config = {
            "connection_name": "meshy-test",
            "output_dir": str(tmp_path / "context"),
        }
        if isinstance(config, dict):
            resolved_config.update(config)
        return SubjectiveMeshy3dAiDataSource(connection=defaults, config=resolved_config)

    return factory


def install_fake_request(datasource, responses, calls):
    queue = list(responses)

    def fake_request(method, url, **kwargs):
        calls.append({"method": method, "url": url, **kwargs})
        if not queue:
            raise AssertionError(f"Unexpected request: {method} {url}")
        return queue.pop(0)

    datasource._http.request = fake_request
    datasource._http.get = lambda url, **kwargs: fake_request("GET", url, **kwargs)


def test_constructor_and_connection_metadata(datasource_factory):
    datasource = datasource_factory()

    assert SubjectiveMeshy3dAiDataSource.api_version() == "v2"
    assert datasource.base_url == "https://api.meshy.ai"
    assert datasource.default_action == "create_text_to_3d_preview"
    assert datasource.connection_name == "meshy-test"

    fields = datasource.connection_schema()
    actions = datasource.actions()

    assert "connection_name" not in fields
    assert fields["api_key"]["type"] == "password"
    assert "default_action" not in fields
    assert "Create Text to 3D Preview" in actions
    assert "Check Task Status" in actions
    assert SubjectiveMeshy3dAiDataSource.icon()
    assert SubjectiveMeshy3dAiDataSource.request_schema()["prompt"]["type"] == "textarea"
    assert SubjectiveMeshy3dAiDataSource.output_schema()["task_id"]["type"] == "text"


def test_string_prompt_defaults_to_text_to_3d_preview(datasource_factory):
    datasource = datasource_factory()
    calls = []
    install_fake_request(
        datasource,
        [FakeResponse(json_data={"result": "task-preview"}, url="https://api.meshy.ai/openapi/v2/text-to-3d")],
        calls,
    )

    result = datasource.run("a wooden stool")

    assert result["success"] is True
    assert result["action"] == "create_text_to_3d_preview"
    assert result["task_id"] == "task-preview"
    assert calls[0]["method"] == "POST"
    assert calls[0]["json"]["prompt"] == "a wooden stool"
    assert calls[0]["json"]["mode"] == "preview"


def test_pipeline_style_action_label_uses_action_mode_aliases(datasource_factory):
    datasource = datasource_factory()
    calls = []
    install_fake_request(
        datasource,
        [FakeResponse(json_data={"result": "task-preview"}, url="https://api.meshy.ai/openapi/v2/text-to-3d")],
        calls,
    )

    result = datasource.run({"_action": "Create Text to 3D Preview", "prompt": "robot bird"})

    assert result["success"] is True
    assert result["action"] == "create_text_to_3d_preview"
    assert calls[0]["json"]["prompt"] == "robot bird"
    assert calls[0]["json"]["mode"] == "preview"


def test_object_and_texture_prompts_run_preview_then_refine_and_download_fbx(datasource_factory, tmp_path, monkeypatch):
    monkeypatch.setattr(meshy_module.time, "sleep", lambda _: None)
    datasource = datasource_factory()
    calls = []
    object_dir = tmp_path / "objects"
    object_dir.mkdir(parents=True, exist_ok=True)
    existing_other_path = object_dir / "task-other_other.fbx"
    existing_other_path.write_bytes(b"existing")

    install_fake_request(
        datasource,
        [
            FakeResponse(json_data={"result": "task-preview"}, url="https://api.meshy.ai/openapi/v2/text-to-3d"),
            FakeResponse(
                json_data={"id": "task-preview", "status": "SUCCEEDED"},
                url="https://api.meshy.ai/openapi/v2/text-to-3d/task-preview",
            ),
            FakeResponse(json_data={"result": "task-refine"}, url="https://api.meshy.ai/openapi/v2/text-to-3d"),
            FakeResponse(
                json_data={
                    "id": "task-refine",
                    "status": "SUCCEEDED",
                    "model_urls": {
                        "fbx": "https://cdn.meshy.ai/model.fbx",
                        "glb": "https://cdn.meshy.ai/model.glb",
                    },
                    "thumbnail_url": "https://cdn.meshy.ai/preview.png",
                },
                url="https://api.meshy.ai/openapi/v2/text-to-3d/task-refine",
            ),
            FakeResponse(
                headers={"Content-Type": "application/octet-stream"},
                url="https://cdn.meshy.ai/model.fbx",
            ),
            FakeResponse(
                json_data=[
                    {
                        "id": "task-refine",
                        "status": "SUCCEEDED",
                        "model_urls": {"fbx": "https://cdn.meshy.ai/model.fbx"},
                    },
                    {
                        "id": "task-other",
                        "status": "SUCCEEDED",
                        "model_urls": {"fbx": "https://cdn.meshy.ai/other.fbx"},
                    },
                    {
                        "id": "task-third",
                        "status": "SUCCEEDED",
                        "model_urls": {"fbx": "https://cdn.meshy.ai/third.fbx"},
                    },
                ],
                url="https://api.meshy.ai/openapi/v2/text-to-3d",
            ),
            FakeResponse(
                headers={"Content-Type": "application/octet-stream"},
                url="https://cdn.meshy.ai/third.fbx",
            ),
            FakeResponse(json_data=[], url="https://api.meshy.ai/openapi/v1/image-to-3d"),
            FakeResponse(json_data=[], url="https://api.meshy.ai/openapi/v1/multi-image-to-3d"),
            FakeResponse(json_data=[], url="https://api.meshy.ai/openapi/v1/retexture"),
            FakeResponse(json_data=[], url="https://api.meshy.ai/openapi/v1/remesh"),
        ],
        calls,
    )

    result = datasource.run(
        {
            "object_prompt": "a low poly lantern",
            "texture_prompt": "painted brass with worn edges",
            "objects_destination_path": str(object_dir),
        }
    )

    assert result["success"] is True
    assert result["preview_task_id"] == "task-preview"
    assert result["task_id"] == "task-refine"
    assert result["pipeline"]["mode"] == "text_to_3d_preview_then_refine"
    assert calls[0]["json"] == {"prompt": "a low poly lantern", "mode": "preview"}
    assert calls[2]["json"]["preview_task_id"] == "task-preview"
    assert calls[2]["json"]["texture_prompt"] == "painted brass with worn edges"
    assert "prompt" not in calls[2]["json"]
    assert calls[4]["url"] == "https://cdn.meshy.ai/model.fbx"
    assert "https://cdn.meshy.ai/other.fbx" not in [call["url"] for call in calls]
    assert "https://cdn.meshy.ai/third.fbx" in [call["url"] for call in calls]
    assert len(result["downloaded_files"]) == 1
    downloaded_path = Path(result["downloaded_files"][0]["path"])
    assert downloaded_path.parent == object_dir
    assert downloaded_path.suffix == ".fbx"
    assert downloaded_path.read_bytes() == b"mesh"
    assert result["asset_sync"]["success"] is True
    assert len(result["asset_sync"]["downloaded_files"]) == 1
    assert len(result["asset_sync"]["already_present_files"]) == 2
    synced_paths = {Path(item["path"]) for item in result["asset_sync"]["downloaded_files"]}
    assert object_dir / "task-third_third.fbx" in synced_paths
    assert (object_dir / "task-third_third.fbx").read_bytes() == b"mesh"
    assert existing_other_path.read_bytes() == b"existing"


def test_create_image_to_3d_waits_for_completion_with_local_file(datasource_factory, tmp_path, monkeypatch):
    monkeypatch.setattr(meshy_module.time, "sleep", lambda _: None)
    image_path = tmp_path / "input.png"
    image_path.write_bytes(b"\x89PNG\r\n\x1a\n")

    datasource = datasource_factory()
    calls = []
    install_fake_request(
        datasource,
        [
            FakeResponse(json_data={"result": "task-image"}, url="https://api.meshy.ai/openapi/v1/image-to-3d"),
            FakeResponse(json_data={"status": "PENDING"}, url="https://api.meshy.ai/openapi/v1/image-to-3d/task-image"),
            FakeResponse(
                json_data={
                    "status": "SUCCEEDED",
                    "model_urls": {"glb": "https://cdn.meshy.ai/model.glb"},
                },
                url="https://api.meshy.ai/openapi/v1/image-to-3d/task-image",
            ),
        ],
        calls,
    )

    result = datasource.run(
        {
            "action": "create_image_to_3d",
            "image_path": str(image_path),
            "wait_for_completion": True,
            "poll_interval_seconds": 0.25,
        }
    )

    assert result["success"] is True
    assert result["task_id"] == "task-image"
    assert result["final_task"]["status"] == "SUCCEEDED"
    assert calls[0]["json"]["image_url"].startswith("data:image/png;base64,")
    assert len(calls) == 3


def test_send_message_sync_notifies_subscribers(datasource_factory):
    datasource = datasource_factory()
    subscriber = Subscriber()
    datasource.subscribe(subscriber)

    calls = []
    install_fake_request(
        datasource,
        [FakeResponse(json_data={"credits": 42}, url="https://api.meshy.ai/openapi/v1/balance")],
        calls,
    )

    response = datasource.send_message({"action": "get_balance"})

    assert response["success"] is True
    assert response["response"]["credits"] == 42
    assert len(subscriber.events) == 1
    assert subscriber.events[0]["response"]["response"]["credits"] == 42


def test_async_mode_delivers_callback(datasource_factory):
    datasource = datasource_factory(async_mode=True)
    responses = []
    calls = []
    install_fake_request(
        datasource,
        [FakeResponse(json_data={"credits": 17}, url="https://api.meshy.ai/openapi/v1/balance")],
        calls,
    )
    datasource.set_response_callback(lambda payload: responses.append(payload))

    datasource.send_message({"action": "get_balance"})
    datasource.wait_for_pending()
    datasource.stop()

    assert len(responses) == 1
    assert responses[0]["success"] is True
    assert responses[0]["response"]["credits"] == 17


def test_missing_api_key_returns_structured_error(tmp_path, monkeypatch):
    monkeypatch.delenv("MESHY_API_KEY", raising=False)
    datasource = SubjectiveMeshy3dAiDataSource(
        connection={
            "async_mode": False,
        },
        config={
            "connection_name": "meshy-test",
            "output_dir": str(tmp_path / "context"),
        },
    )

    result = datasource.run({"action": "get_balance"})

    assert result["success"] is False
    assert result["error"]["type"] == "configuration_error"


def test_process_input_uses_pipeline_path_and_notifies(datasource_factory):
    datasource = datasource_factory()
    subscriber = Subscriber()
    datasource.subscribe(subscriber)

    calls = []
    install_fake_request(
        datasource,
        [FakeResponse(json_data={"credits": 11}, url="https://api.meshy.ai/openapi/v1/balance")],
        calls,
    )

    response = datasource.process_input({"action": "get_balance"})

    assert response["success"] is True
    assert len(subscriber.events) == 1
    assert subscriber.events[0]["response"]["response"]["credits"] == 11
