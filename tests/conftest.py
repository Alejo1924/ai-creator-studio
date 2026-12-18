import json
from pathlib import Path

import pytest

from tests.mocks.comfy_mock import ComfyMock

FIXTURES = Path(__file__).parent / "fixtures"


@pytest.fixture
def comfy():
    with ComfyMock() as m:
        yield m


@pytest.fixture
def workflow_sfw():
    return json.loads((FIXTURES / "workflow_sfw_image.json").read_text())
