# Description

Web tool that creates a road map with traffic, accidentes, inversion index, inversion and a regression model.

# Directory map

./app/ Python app and code
./datos/ Raw and treated data with python to extract it
./db/ 4 Sql archives for creating database tables
./docs Documentation
./web/ JavaScript and css archvies for web creation and handling

# Commands

Start service: docker compose up -d
State: docker compose ps
Check logs: docker compose logs -f
Stop services: docker compose down

Run these in the core folder

# Conventions

Use docker compose as main way to start the environment
Use .env for credentials
Document the units of each variable and validate the data before acting

# Quirks

The infrastructure is with PostgreSQL, Python and Nginx, all built in docker containers.
Dont confuse the predictive model for inversion with the inversion index
