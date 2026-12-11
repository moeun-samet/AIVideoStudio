class StudioException(Exception):
    """Base exception for AI Video Studio application."""
    pass

class ConfigurationError(StudioException):
    """Raised when configuration or API keys are missing or invalid."""
    pass

class GeminiServiceError(StudioException):
    """Raised when an error occurs during Gemini AI processing."""
    pass

class VoCPMTTSError(StudioException):
    """Raised when an error occurs during VoCPM TTS synthesis."""
    pass

class VideoProcessingError(StudioException):
    """Raised when FFmpeg or video manipulation fails."""
    pass
