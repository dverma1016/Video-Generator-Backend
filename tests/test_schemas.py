from app.schemas import ProjectCreate, StoryPackage


def test_project_defaults_to_fast_vertical_profile():
    project = ProjectCreate()
    assert project.language == "Hindi"
    assert project.target_duration == 90
    assert project.resolution == "1080x1920"


def _beat(number: int, **extra) -> dict:
    return {"beat_number": number, "text": "एक छोटी कहानी।", "visual_prompt": "Meera in a village", **extra}


def test_story_sorts_beats_and_forces_first_image():
    character = {"character_id": "hero", "name": "Meera", "appearance_en": "A 12-year-old girl with braided hair and a yellow kurta"}
    story = StoryPackage.model_validate({
        "title": "कहानी", "selected_genre": "Moral Story", "summary": "सार", "characters": [character],
        "beats": [_beat(3), _beat(2), _beat(1, new_image=False), _beat(4)],
    })
    assert [beat.beat_number for beat in story.beats] == [1, 2, 3, 4]
    assert story.beats[0].new_image is True
    assert story.beats[0].speaker == "narrator"
