from core.crud import Crud

from .models import Certificate, Document

app_name = "compliance"

certificate_crud = Crud(
    Certificate, "certificate",
    fields=["kind", "number", "issuer", "issued_on", "expires_on", "file", "notes"],
    columns=[("Titre", "kind"), ("Numéro", "number"), ("Délivré par", "issuer"), ("Délivré le", "issued_on"),
             ("Expire le", "expires_on"), ("Jours restants", "days_left")],
    title="Certificats télépilote", search=["number", "issuer"], filters=["kind"],
)
document_crud = Crud(
    Document, "document",
    fields=["title", "category", "reference", "aircraft", "issued_on", "expires_on", "file", "notes"],
    columns=[("Titre", "title"), ("Catégorie", "category"), ("Référence", "reference"), ("Aéronefs", "aircraft"),
             ("Expire le", "expires_on"), ("Jours restants", "days_left")],
    title="Documents & conformité", search=["title", "reference", "notes"], filters=["category"],
)

urlpatterns = [*certificate_crud.urls(app_name), *document_crud.urls(app_name)]
