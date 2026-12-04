import os
from backend.python.compute.ai_runtime.providers.gemini import GeminiLLMProvider
from backend.python.compute.ai_runtime.providers.openai import OpenAILLMProvider
from backend.python.compute.ai_runtime.providers.anthropic import AnthropicLLMProvider
from backend.python.compute.ai_runtime.providers.deepseek import DeepSeekLLMProvider
from backend.python.compute.ai_runtime.providers.ollama import OllamaLLMProvider

class NoModelConfigured(RuntimeError):
  """No language model is available, so no AI output can be produced."""


_ENV_KEY_MAP = {
  "gemini": ("GEMINI_API_KEY", "GOOGLE_API_KEY"),
  "openai": ("OPENAI_API_KEY",),
  "anthropic": ("ANTHROPIC_API_KEY",),
  "deepseek": ("DEEPSEEK_API_KEY",),
}


class ProviderRegistry:
  """
  Unified registry mapping LLM names to concrete client implementations across CAIR and Evidence-RAG.
  """
  _ACTIVE_PROVIDER = None
  _KEYS = {
    "gemini": None,
    "openai": None,
    "anthropic": None,
    "deepseek": None
  }

  @classmethod
  def set_active_provider(cls, name):
    cls._ACTIVE_PROVIDER = name

  @classmethod
  def get_active_provider_name(cls):
    return cls._ACTIVE_PROVIDER

  @classmethod
  def set_api_key(cls, name, key):
    if name in cls._KEYS:
      cls._KEYS[name] = key

  @classmethod
  def get_api_key(cls, name):
    return cls._KEYS.get(name)

  @classmethod
  def resolve_api_key(cls, name):
    in_mem = cls._KEYS.get(name)
    if in_mem:
      return in_mem
    for env_var in _ENV_KEY_MAP.get(name, ()):
      val = os.getenv(env_var)
      if val:
        return val
    return None

  @classmethod
  def is_provider_configured(cls, name):
    if not name or name == "test-double":
      return False
    if name == "ollama":
      return cls._ACTIVE_PROVIDER == "ollama" or bool(os.getenv("PERSEPHONE_OLLAMA_MODEL"))
    return bool(cls.resolve_api_key(name))

  @classmethod
  def get_provider(cls, name=None):
    provider_name = name or cls._ACTIVE_PROVIDER
    
    if provider_name == "gemini":
      return GeminiLLMProvider(api_key=cls.resolve_api_key("gemini"))
    elif provider_name == "openai":
      return OpenAILLMProvider(api_key=cls.resolve_api_key("openai"))
    elif provider_name == "anthropic":
      return AnthropicLLMProvider(api_key=cls.resolve_api_key("anthropic"))
    elif provider_name == "deepseek":
      return DeepSeekLLMProvider(api_key=cls.resolve_api_key("deepseek"))
    elif provider_name == "ollama":
      return OllamaLLMProvider()
    
    raise NoModelConfigured("No language model is configured. Choose a provider and add its API key, or run Ollama.")
