# The benchmark's client: the library's dependencies plus arangoimport, on the same
# Docker network as the database. The library itself is mounted from the checkout.
FROM python:3.11-slim
COPY --from=arangodb:3.12 /usr/bin/arangoimport /usr/bin/arangoimport
COPY --from=arangodb:3.12 /etc/arangodb3/arangoimport.conf /etc/arangodb3/arangoimport.conf
COPY pyproject.toml /tmp/pyproject.toml
RUN python -c "import tomllib; print('\n'.join(tomllib.load(open('/tmp/pyproject.toml', 'rb'))['project']['dependencies']))" > /tmp/requirements.txt \
    && pip install --no-cache-dir -q -r /tmp/requirements.txt
