# ServiceFlow – Multi-Provider Service Booking & Maintenance Management Platform

## About the Project
ServiceFlow is a web-based platform designed to simplify service booking and maintenance management. It connects customers with service providers and helps manage service requests efficiently.

## Features
- Customer registration and login
- Service booking and appointment scheduling
- Service provider management
- Automatic provider assignment based on service category and location
- Service request acceptance and status tracking
- Admin dashboard for provider approval and management
- Invoice generation after service completion

## Technologies Used
- **Backend:** Python, Flask
- **Frontend:** HTML, CSS, JavaScript
- **Database:** MySQL
- **Database Management:** phpMyAdmin

## Service Categories
- AC Repair
- Refrigerator Repair
- Washing Machine Repair
- Laptop Repair
- Plumbing
- Electrical

## How to Run the Project
1. Install Python and required dependencies.
2. Start WAMP Server.
3. Open phpMyAdmin and create the `serviceflow` database.
4. Import the project database SQL file, if available.
5. Open the project folder in VS Code.
6. Install dependencies using:

   `pip install -r requirements.txt`

7. Run the Flask application:

   `python app.py`

8. Open your browser and visit:

   `http://127.0.0.1:5000`

## Project Purpose
The main purpose of ServiceFlow is to make service booking, provider assignment, request tracking, and maintenance management easier and more organized.
