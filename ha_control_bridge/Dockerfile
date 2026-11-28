FROM python:3.13-alpine
WORKDIR /app
COPY bridge.py index.html /app/
RUN addgroup -S bridge && adduser -S -G bridge bridge
USER bridge
EXPOSE 8099
CMD ["python", "-B", "/app/bridge.py"]
