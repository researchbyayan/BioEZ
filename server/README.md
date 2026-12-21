---
title: BioEZ Server
sdk: docker
app_port: 7860
---

# BioEZ Server

Backend API service for BioEZ. Handles Neon Auth verification, encrypted user API key storage, rate limits, health checks (`/healthz`), and remote biology answers.

- No shared AI keys are stored here; users provide their own keys.
- Chat history stays in Neon.
