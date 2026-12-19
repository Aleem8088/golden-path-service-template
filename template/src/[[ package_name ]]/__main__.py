"""Process entrypoint: ``python -m <package>``.

Shutdown sequence in Kubernetes:
1. Pod is marked Terminating and removed from Service endpoints; the preStop
   sleep keeps the process serving while that propagates to every node.
2. Kubelet sends SIGTERM. Uvicorn stops accepting connections and waits up to
   ``shutdown_timeout_seconds`` for in-flight requests to finish.
3. The lifespan ``finally`` block closes the DB pool and flushes spans.
"""

import uvicorn

from .app import create_app
from .config import get_settings
from .logs import configure_logging


def main() -> None:
    settings = get_settings()
    configure_logging(settings.log_level, settings.service_name, settings.version)
    config = uvicorn.Config(
        create_app(settings),
        host=settings.host,
        port=settings.port,
        log_config=None,
        access_log=False,
        server_header=False,
        timeout_graceful_shutdown=settings.shutdown_timeout_seconds,
        lifespan="on",
    )
    uvicorn.Server(config).run()


if __name__ == "__main__":
    main()
