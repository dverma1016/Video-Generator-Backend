import pytest

from app.services.paths import project_dir


def test_rejects_path_traversal():
    with pytest.raises(ValueError):
        project_dir("../outside")

