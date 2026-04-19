"""Configuration management for ARKS."""

import logging
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict

import yaml

logger = logging.getLogger(__name__)


@dataclass
class ModelConfig:
    """Configuration for an LLM model."""

    model_name: str
    api_base: str
    api_key: str
    temperature: float = 0.0
    max_tokens: int = 2048


@dataclass
class ExecutionConfig:
    """Configuration for execution parameters."""

    cost_lambda: float = 0.3
    quality_threshold: float = 0.85
    retry_threshold: float = 0.5
    max_retries_per_level: int = 2
    max_total_retries: int = 5
    l1_top_k: int = 5
    l2_max_depth: int = 3
    beam_width: int = 3
    max_concurrent: int = 3
    max_budget: float = 0.05


@dataclass
class IndexConfig:
    """Configuration for index storage."""

    store_type: str = "json"
    json_path: str = "data/sample_index.json"
    hybrid_alpha: float = 0.5


@dataclass
class ARKSConfig:
    """Main configuration for ARKS system."""

    router_model: ModelConfig
    executor_model: ModelConfig
    evaluator_model: ModelConfig
    execution: ExecutionConfig = field(default_factory=ExecutionConfig)
    index: IndexConfig = field(default_factory=IndexConfig)


def resolve_env_vars(value: Any) -> Any:
    """Resolve ${ENV_VAR} patterns in config values."""
    if isinstance(value, str) and value.startswith("${") and value.endswith("}"):
        env_var = value[2:-1]
        return os.environ.get(env_var, "")
    return value


def _resolve_dict_env_vars(d: Dict[str, Any]) -> Dict[str, Any]:
    """Recursively resolve env vars in a dict."""
    result = {}
    for k, v in d.items():
        if isinstance(v, dict):
            result[k] = _resolve_dict_env_vars(v)
        else:
            result[k] = resolve_env_vars(v)
    return result


def load_config(path: str = "config.yaml") -> ARKSConfig:
    """Load configuration from YAML file."""
    config_path = Path(path)

    if not config_path.exists():
        # Try relative to this file's directory
        alt_path = Path(__file__).parent.parent / path
        if alt_path.exists():
            config_path = alt_path
        else:
            raise FileNotFoundError(f"Config file not found: {path}")

    logger.debug(f"[LOAD_CONFIG] Loading from: {config_path.absolute()}")

    with open(config_path, "r", encoding="utf-8") as f:
        raw_config = yaml.safe_load(f)

    logger.debug(
        f"[LOAD_CONFIG] Raw YAML router model: {raw_config.get('models', {}).get('router', {}).get('model_name', 'NOT FOUND')}"
    )
    logger.debug(
        f"[LOAD_CONFIG] Raw YAML evaluator model: {raw_config.get('models', {}).get('evaluator', {}).get('model_name', 'NOT FOUND')}"
    )

    # Resolve environment variables
    config_dict = _resolve_dict_env_vars(raw_config)

    # Build nested config objects
    router_cfg = config_dict.get("models", {}).get("router", {})
    executor_cfg = config_dict.get("models", {}).get("executor", {})
    evaluator_cfg = config_dict.get("models", {}).get("evaluator", {})
    execution_cfg = config_dict.get("execution", {})
    index_cfg = config_dict.get("index", {})

    logger.debug(f"[LOAD_CONFIG] After parsing - Router cfg: {router_cfg}")
    logger.debug(f"[LOAD_CONFIG] After parsing - Evaluator cfg: {evaluator_cfg}")

    return ARKSConfig(
        router_model=ModelConfig(**router_cfg),
        executor_model=ModelConfig(**executor_cfg),
        evaluator_model=ModelConfig(**evaluator_cfg),
        execution=ExecutionConfig(**execution_cfg),
        index=IndexConfig(**index_cfg),
    )
