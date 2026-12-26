"""One shared connection pool, so requests reuse open HTTPS connections."""
import requests

session = requests.Session()
