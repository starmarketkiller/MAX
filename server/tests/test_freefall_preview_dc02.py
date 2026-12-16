import sys
from pathlib import Path
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from jarvis_v1.freefall_preview import preview_fixture

def fixture(mode="dry-run"):
    return [{"type":"text","text":'{"mode":"'+mode+'","label":"private"}'},
            {"type":"image","mimeType":"image/jpeg","data":"synthetic"}]

def test_projection():
    out=preview_fixture(fixture())
    assert out["mode"]=="SYNTHETIC_PREVIEW"
    assert out["executed"] is out["real_result"] is out["image_processed"] is False
    assert "private" not in str(out) and "synthetic" not in str(out)

@pytest.mark.parametrize("mode",["drive","background","guide","unknown"])
def test_mode(mode):
    with pytest.raises(ValueError): preview_fixture(fixture(mode))

@pytest.mark.parametrize("blocks",[None,[],[1,2],[{},{}]])
def test_shape(blocks):
    with pytest.raises(ValueError): preview_fixture(blocks)

def test_mime():
    b=fixture(); b[1]["mimeType"]="text/html"
    with pytest.raises(ValueError): preview_fixture(b)

def test_large():
    b=fixture(); b[0]["text"]="x"*4097
    with pytest.raises(ValueError): preview_fixture(b)
