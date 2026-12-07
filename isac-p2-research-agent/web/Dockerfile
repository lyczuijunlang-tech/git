FROM node:24-alpine AS frontend
WORKDIR /ui
COPY frontend/package*.json .
RUN --mount=type=cache,target=/root/.npm npm ci
COPY frontend/ .
RUN npm run build
FROM maven:3.9-eclipse-temurin-21 AS build
WORKDIR /build
COPY pom.xml .
COPY src ./src
COPY --from=frontend /ui/dist/ ./src/main/resources/static/
RUN --mount=type=cache,target=/root/.m2 mvn -B -ntp package
FROM eclipse-temurin:21-jre-alpine
COPY --from=build /build/target/research.jar /research.jar
USER 65534:65534
ENTRYPOINT ["java","-jar","/research.jar"]
