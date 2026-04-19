"""Application configuration loader"""

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List

import yaml


@dataclass
class AppConfig:
    """Application configuration."""
    name: str = "ARKS Knowledge Base"
    debug: bool = False
    host: str = "0.0.0.0"
    port: int = 8501


@dataclass
class StorageConfig:
    """Storage configuration."""
    data_dir: str = "data"
    documents_dir: str = "data/documents"
    sessions_db: str = "data/sessions.db"
    mindmaps_dir: str = "data/mindmaps"


@dataclass
class UploadConfig:
    """Upload configuration."""
    max_file_size_mb: int = 50
    allowed_extensions: List[str] = field(default_factory=lambda: ["pdf", "epub", "mobi", "txt"])
    chunk_size_for_streaming_mb: int = 10


@dataclass
class ChatConfig:
    """Chat configuration."""
    max_history_turns: int = 10
    max_prompt_ratio: float = 0.7
    default_session_title: str = "New Session"


@dataclass
class MindMapConfig:
    """Mind map configuration."""
    max_depth: int = 4
    max_nodes_per_level: int = 20
    min_node_content_chars: int = 50
    max_node_text_chars: int = 200


@dataclass
class Config:
    """Root configuration."""
    app: AppConfig = field(default_factory=AppConfig)
    storage: StorageConfig = field(default_factory=StorageConfig)
    upload: UploadConfig = field(default_factory=UploadConfig)
    chat: ChatConfig = field(default_factory=ChatConfig)
    mindmap: MindMapConfig = field(default_factory=MindMapConfig)


def _resolve_env_vars(value: Any) -> Any:
    """Recursively resolve environment variables in config values."""
    if isinstance(value, str):
        # Handle ${ENV_VAR} syntax
        if value.startswith("${") and value.endswith("}"):
            env_var = value[2:-1]
            return os.environ.get(env_var, value)
        return value
    elif isinstance(value, dict):
        return {k: _resolve_env_vars(v) for k, v in value.items()}
    elif isinstance(value, list):
        return [_resolve_env_vars(item) for item in value]
    return value


def _dict_to_config(data: Dict[str, Any], config_type: type) -> Any:
    """Convert a dictionary to a config dataclass."""
    if not isinstance(data, dict):
        return data

    # Get the fields from the dataclass
    import dataclasses
    fields = {f.name: f.type for f in dataclasses.fields(config_type)}

    kwargs = {}
    for key, value in data.items():
        if key in fields:
            field_type = fields[key]
            if isinstance(value, dict) and not isinstance(field_type, type(dict)):
                # Recursively convert nested config
                # Find the corresponding dataclass type
                nested_type = _get_nested_type(config_type, key)
                if nested_type:
                    kwargs[key] = _dict_to_config(value, nested_type)
                else:
                    kwargs[key] = value
            else:
                kwargs[key] = value
        else:
            kwargs[key] = value

    return config_type(**kwargs)


def _get_nested_type(config_type: type, key: str) -> type | None:
    """Get the dataclass type for a nested config field."""
    if hasattr(config_type, "__dataclass_fields__"):
        field_info = config_type.__dataclass_fields__.get(key)
        if field_info:
            field_type = field_info.type
            # Handle Optional types
            if hasattr(field_type, "__origin__"):
                # It's a generic type like Optional[X] or List[X]
                args = getattr(field_type, "__args__", [])
                for arg in args:
                    if isinstance(arg, type) and arg != type(None):
                        return arg
            elif isinstance(field_type, type):
                return field_type
    return None


def load_config(config_path: str = "app_config.yaml") -> Config:
    """
    Load configuration from a YAML file.

    Args:
        config_path: Path to the config file

    Returns:
        Config object
    """
    path = Path(config_path)

    if not path.exists():
        # Return default config
        return Config()

    with open(path, "r", encoding="utf-8") as f:
        data = yaml.safe_load(f)

    if not data:
        return Config()

    # Resolve environment variables
    data = _resolve_env_vars(data)

    # Convert to config objects
    config = Config()
    if "app" in data:
        config.app = _dict_to_config(data["app"], AppConfig)
    if "storage" in data:
        config.storage = _dict_to_config(data["storage"], StorageConfig)
    if "upload" in data:
        config.upload = _dict_to_config(data["upload"], UploadConfig)
    if "chat" in data:
        config.chat = _dict_to_config(data["chat"], ChatConfig)
    if "mindmap" in data:
        config.mindmap = _dict_to_config(data["mindmap"], MindMapConfig)

    return config


# Global config instance
_config: Config | None = None


def get_config() -> Config:
    """Get the global config instance."""
    global _config
    if _config is None:
        _config = load_config()
    return _config


# Convenience accessors
config = get_config()
