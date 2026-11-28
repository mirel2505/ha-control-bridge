FROM python:3.13-alpine
WORKDIR /app
COPY bridge.py mcp_server.py main.py index.html /app/
RUN addgroup -S bridge && adduser -S -G bridge bridge
USER bridge
EXPOSE 8099 8100
CMD ["python", "-B", "/app/main.py"]
