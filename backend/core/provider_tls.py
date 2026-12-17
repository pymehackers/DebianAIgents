"""Certificate approval for one self-hosted model server at a time."""

import hashlib
import ssl
from urllib.parse import urlsplit

import requests


def fEndpoint(pProvider, pBaseUrl):
  """Only the three user-configurable HTTPS providers can use a local pin."""
  from backend.providers import factory
  if not factory.fIsSelfHosted(pProvider) or not isinstance(pBaseUrl, str):
    raise ValueError("Choose a self-hosted provider with an HTTPS URL.")
  vUrl = urlsplit(pBaseUrl)
  if (vUrl.scheme != "https" or not vUrl.hostname or vUrl.port == 0
      or vUrl.username is not None or vUrl.query or vUrl.fragment
      or "\\" in pBaseUrl or any(vChar.isspace() for vChar in pBaseUrl)):
    raise ValueError("Enter an HTTPS base URL without credentials, query or fragment.")
  return vUrl.hostname, vUrl.port or 443


def fDescribeCertificate(pPem):
  """Accept one bounded public certificate, never a path or a trust bundle."""
  if not isinstance(pPem, str) or not 0 < len(pPem) <= 32768:
    raise ValueError("Invalid provider certificate.")
  vDer = ssl.PEM_cert_to_DER_cert(pPem)
  vPem = ssl.DER_cert_to_PEM_cert(vDer)
  if vPem.strip() != pPem.strip():
    raise ValueError("Expected one PEM certificate.")
  vContext = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
  try:
    vContext.load_verify_locations(cadata=vDer)
  except ssl.SSLError as vError:
    raise ValueError("Invalid provider certificate.") from vError
  return {"pem": vPem, "sha256": hashlib.sha256(vDer).digest().hex(":").upper()}


def fReadCertificate(pProvider, pBaseUrl):
  """Preview the leaf with a TLS handshake only, without an HTTP request."""
  tEndpoint = fEndpoint(pProvider, pBaseUrl)
  return fDescribeCertificate(ssl.get_server_certificate(tEndpoint, timeout=5))


def fValidateCertificate(pProvider, pBaseUrl, pCertificate):
  """The public certificate saved with the agent must match the approved hash."""
  fEndpoint(pProvider, pBaseUrl)
  if not isinstance(pCertificate, dict):
    raise ValueError("Expected a provider certificate and its SHA-256 fingerprint.")
  dCertificate = fDescribeCertificate(pCertificate.get("pem"))
  if dCertificate["sha256"] != pCertificate.get("sha256"):
    raise ValueError("Provider certificate fingerprint mismatch.")
  return dCertificate


class CertificateAdapter(requests.adapters.HTTPAdapter):
  """Verify the chain and dates, identifying the peer by its exact leaf hash.

  urllib3 checks assert_fingerprint instead of the DNS name, before any HTTP
  bytes are sent. This also handles a LAN certificate reached over loopback.
  Even a replacement signed by the same authority needs fresh approval.
  """

  def __init__(self, pCertificate):
    self.vContext = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    self.vContext.load_verify_locations(cadata=pCertificate["pem"])
    self.vFingerprint = pCertificate["sha256"]
    super().__init__()

  def build_connection_pool_key_attributes(self, pRequest, pVerify, pCert=None):
    dHost, dPool = super().build_connection_pool_key_attributes(pRequest, pVerify, pCert)
    dPool.update(ssl_context=self.vContext, assert_fingerprint=self.vFingerprint)
    return dHost, dPool


def fRequest(pCertificate, pMethod, pUrl, **pdOptions):
  """Keep the extra trust local to this request, including vLLM model lists."""
  with requests.Session() as vSession:
    vSession.trust_env = False
    vSession.mount("https://", CertificateAdapter(pCertificate))
    return vSession.request(pMethod, pUrl, allow_redirects=False, **pdOptions)
