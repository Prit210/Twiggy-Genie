from fastmcp.server.auth.providers.jwt import JWTVerifier
from fastmcp.server.dependencies import get_access_token
from sqlalchemy.orm import Session

from src.config import settings
from src.models import User


def build_jwt_verifier() -> JWTVerifier:
    """Configure FastMCP JWTVerifier using shared HS256 secret, issuer, and audience."""
    return JWTVerifier(
        public_key=settings.jwt_secret,
        algorithm=settings.jwt_algorithm,
        issuer=settings.jwt_issuer,
        audience=settings.jwt_audience,
    )


def get_authenticated_user(db: Session) -> User:
    """Extract the `sub` claim from FastMCP's auth context and load the User row."""
    access_token = get_access_token()
    if access_token is None:
        raise PermissionError("Authentication required: missing Bearer JWT.")

    user_id = access_token.claims.get("sub")
    if not user_id:
        raise PermissionError("Invalid Bearer JWT: missing 'sub' claim.")

    user = db.get(User, user_id)
    if user is None:
        raise PermissionError(f"Authenticated user '{user_id}' not found.")
    return user
