"""Usage: python clients/soap_client.py [resourceId] [baseUrl]"""
import sys

from zeep import Client
from zeep.exceptions import Fault

resource = sys.argv[1] if len(sys.argv) > 1 else "4142-R1"
base = sys.argv[2] if len(sys.argv) > 2 else "http://localhost:8000"
try:
    print(Client(f"{base}/soap?wsdl").service.GetAvailability(resourceId=resource))
except Fault as error:
    print(f"SOAP Fault: {error.code}: {error.message}")
    sys.exit(1)
