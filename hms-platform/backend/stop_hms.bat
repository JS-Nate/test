@echo off
taskkill /FI "WINDOWTITLE eq API Gateway" /T /F
taskkill /FI "WINDOWTITLE eq Camera Service" /T /F
taskkill /FI "WINDOWTITLE eq Gaze Worker" /T /F
taskkill /FI "WINDOWTITLE eq Emotion Worker" /T /F
taskkill /FI "WINDOWTITLE eq Stress Worker" /T /F
taskkill /FI "WINDOWTITLE eq Posture Worker" /T /F
taskkill /FI "WINDOWTITLE eq Mouse Worker" /T /F
taskkill /FI "WINDOWTITLE eq Voice Worker" /T /F
taskkill /FI "WINDOWTITLE eq HR Worker" /T /F