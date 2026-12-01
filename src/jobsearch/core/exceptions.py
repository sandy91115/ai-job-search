class JobSearchError(Exception):
    """An expected error whose message is safe to display to the user."""


class ConfigurationError(JobSearchError):
    pass


class DatabaseError(JobSearchError):
    pass


class IntegrationError(JobSearchError):
    pass
