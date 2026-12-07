"""Config: the YAML format (schema.py) and how files are read (load.py)."""

from foamtools.config.load import load_config, material_library
from foamtools.config.schema import CaseConfig

__all__ = ["CaseConfig", "load_config", "material_library"]
