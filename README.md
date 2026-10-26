# AI Productivity and Calendar Assistant

**EGR404 Fall 2026 - University of Rhode Island**

## Members
Benson You

Joel Zumbahlen

## Project Description
The project aims to create an AI-powered personal productivity application to simplify routine events, and task management through reminders and calendar events. Compared to calendar apps where the user manually enters and organizes event information, the application aims to make inputting events easier by using a natural language interface. Similarly, a model can assist with the workflow of importing a schedule via screenshot.

The application will feature a web interface, displaying an agenda of upcoming tasks and events, a calendar view, as well as task organization tools. It features notification delivery to ensure the user is aware of upcoming tasks as well as a daily summary of items the user should be aware of, with both lists for today and upcoming events, influenced by a priority system. Users can utilize both the web interface or the AI conversation to create and manage tasks and events in their calendar, with the potential to support voice input based off Lab 6’s voice note dump. 

## Resources
-	Will use **React** and **Vite** for the frontend, **FastAPI** with Python for the backend. **SQLite** as a database with Supabase implementation as a stretch.
-	Other useful tools include **OpenAI API**, [**Google Calendar API**](https://github.com/kuzmoyev/google-calendar-simple-api), for calendar integration, [**APScheduler**](https://pypi.org/project/APScheduler/), for notification scheduling, and **Google Calendar Simple API**, a Python wrapper for Google Calendar API.
-	EGR404 Lab 6 will be useful for input synthesis and potential voice note processing, and Lab 4 for implementing a RAG pipeline.
-	Claude Code and OpenAI Codex will be the primary development tool for writing code.

## Deliverables
Functional web app that demonstrates task/event creation capability from natural language. Demo includes screenshot interpretation into a calendar event, as well as use cases from a student standpoint (i.e. Remind me EGR404 lab is due Wednesday). Support task management, dashboard featuring an agenda/task overview, AI chat implementation. 

## Timeline
1.	Initial setup: Establish architecture and useful tools 
2.	Model task recognition, format, management. Define necessary operations.
3.	Basic Streamlit interface and dashboard with SQLite database persistence 
4.	AI Assistant integration (basic chat functionality with OpenAI API, expected response)
5.	AI Structuring and Tools (tool calls, output structure), allow AI to perform task-management tools and operations.
6.	Start frontend React development, integrate FastAPI and backend
7.	Calendar Integration – Integrate with Google Calendar events, attempt notification delivery
8.	Visual recognition – Interpret screenshots, create events, if necessary, events to be approved.
9.	Final database integration, application tests, potential voice input if time permits
