ARG API_BASE
FROM ${API_BASE} AS api
COPY --chown=10001:10001 backend/ /app/
USER root
RUN python -c "from pathlib import Path; Path('/app/alembic/__init__.py').unlink(missing_ok=True)"
USER swarm

FROM ${API_BASE} AS mission
WORKDIR /mission
COPY --chown=1000:10001 frontend/ /mission/
CMD ["python","-m","hermes_mission_control.hosted"]
