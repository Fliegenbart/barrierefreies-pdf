# Java PDF/UA service Dockerfile
FROM eclipse-temurin:17-jdk-alpine as builder

WORKDIR /app

# Copy Maven wrapper and pom
COPY pom.xml .
COPY .mvn .mvn
COPY mvnw .

# Download dependencies
RUN ./mvnw dependency:go-offline -B || \
    (apk add --no-cache maven && mvn dependency:go-offline -B)

# Copy source and build
COPY src ./src

RUN ./mvnw package -DskipTests || \
    (apk add --no-cache maven && mvn package -DskipTests)

# Runtime image
FROM eclipse-temurin:17-jre-alpine

WORKDIR /app

# Install fonts
RUN apk add --no-cache \
    fontconfig \
    ttf-dejavu \
    font-noto \
    && fc-cache -f

# Copy JAR from builder
COPY --from=builder /app/target/*.jar app.jar

# Copy fonts
COPY src/main/resources/fonts/ /app/fonts/

# Expose port
EXPOSE 8080

# Health check
HEALTHCHECK --interval=30s --timeout=10s --start-period=30s --retries=3 \
    CMD wget -q --spider http://localhost:8080/health || exit 1

# Run
ENTRYPOINT ["java", "-jar", "app.jar"]
