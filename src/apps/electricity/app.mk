# Electricity price: the ElprisAPI key (reserve and cross-check, see electricity.c) is read from the private file
# secrets/elprisapi-key (not in git). Without it the app only uses Energi Data Service, as before.
CFLAGS_electricity := -DELPRISAPI_KEY=\"$(shell cat $(SECRETS)/elprisapi-key 2>/dev/null)\"
