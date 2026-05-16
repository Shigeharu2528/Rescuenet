from PIL import Image
import imagehash
import random


def detect_species(image: Image.Image) -> dict:
    """
    Mock species detection.
    Returns dict with 'species' and 'confidence'.
    Replace with real SpeciesNet inference later.
    """
    species_list = ["Dog", "Cat", "Cow", "Bird", "Monkey", "Other"]
    return {
        "species": random.choice(species_list),
        "confidence": round(random.uniform(0.85, 0.99), 2)
    }


def assess_severity(image: Image.Image) -> str:
    """
    Mock injury severity assessment.
    Returns one of: 'none', 'minor', 'moderate', 'severe'.
    Replace with real EfficientNetV2S classifier later.
    """
    return random.choice(["none", "minor", "moderate", "severe"])


def compute_phash(image: Image.Image) -> str:
    """
    Compute perceptual hash of an image for duplicate detection.
    Returns hash as a hex string.
    """
    return str(imagehash.phash(image))
