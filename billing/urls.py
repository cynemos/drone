from django.urls import path

from core.crud import Crud

from . import views as v
from .models import Clause, Client, Expense, Service

app_name = "billing"

client_crud = Crud(
    Client, "client",
    fields=["name", "kind", "status", "source", "contact", "siret", "vat_number", "address", "postcode", "city", "country",
            "email", "phone", "notes"],
    columns=[("Client", "name"), ("Statut", "status"), ("Type", "kind"), ("Ville", "city"), ("E-mail", "email"),
             ("Téléphone", "phone")],
    title="Clients et prospects", icon="user", search=["name", "contact", "city", "email", "siret"],
    filters=["status", "kind"], detail_url="billing:client_detail",
    fieldsets=[("Client", ["name", "kind", "status", "source", "contact", "siret", "vat_number"]),
               ("Adresse", ["address", "postcode", "city", "country"]), ("Contact", ["email", "phone", "notes"])],
)
service_crud = Crud(
    Service, "service", fields=["name", "category", "description", "unit", "unit_price", "active"],
    columns=[("Prestation", "name"), ("Catégorie", "category"), ("Unité", "unit"), ("Prix HT", "unit_price"),
             ("Active", "active")],
    title="Catalogue de prestations", icon="list", search=["name", "description"], filters=["category", "active"],
)
clause_crud = Crud(
    Clause, "clause", fields=["title", "kind", "text", "default"],
    columns=[("Clause", "title"), ("Type", "kind"), ("Par défaut", "default")],
    title="Clauses de contrat", icon="file", search=["title", "text"], filters=["kind"],
)
expense_crud = Crud(
    Expense, "expense",
    fields=["date", "label", "category", "amount", "supplier", "depreciation_years", "aircraft", "mission", "receipt", "notes"],
    columns=[("Date", "date"), ("Libellé", "label"), ("Catégorie", "category"), ("Montant", "amount"),
             ("Fournisseur", "supplier"), ("Justificatif", "receipt")],
    title="Dépenses", icon="euro", search=["label", "supplier", "notes"], filters=["category", "aircraft"],
    fieldsets=[("Dépense", ["date", "label", "category", "amount", "supplier", "receipt"]),
               ("Affectation", ["depreciation_years", "aircraft", "mission", "notes"])],
)

urlpatterns = [
    path("devis/", v.quote_list, name="quote_list"),
    path("devis/nouveau/", v.quote_edit, name="quote_create"),
    path("devis/<int:pk>/", v.quote_detail, name="quote_detail"),
    path("devis/<int:pk>/modifier/", v.quote_edit, name="quote_edit"),
    path("devis/<int:pk>/statut/", v.quote_status, name="quote_status"),
    path("devis/<int:pk>/facturer/", v.quote_to_invoice, name="quote_to_invoice"),
    path("devis/<int:pk>/acompte/", v.quote_deposit, name="quote_deposit"),
    path("devis/<int:pk>/dupliquer/", v.quote_duplicate, name="quote_duplicate"),
    path("devis/<int:pk>/supprimer/", v.quote_delete, name="quote_delete"),
    path("factures/", v.invoice_list, name="invoice_list"),
    path("factures/nouvelle/", v.invoice_edit, name="invoice_create"),
    path("factures/<int:pk>/", v.invoice_detail, name="invoice_detail"),
    path("factures/<int:pk>/modifier/", v.invoice_edit, name="invoice_edit"),
    path("factures/<int:pk>/emettre/", v.invoice_issue, name="invoice_issue"),
    path("factures/<int:pk>/avoir/", v.invoice_credit, name="invoice_credit"),
    path("factures/<int:pk>/supprimer/", v.invoice_delete, name="invoice_delete"),
    path("factures/<int:pk>/encaissement/", v.payment_add, name="payment_add"),
    path("encaissement/<int:pk>/supprimer/", v.payment_delete, name="payment_delete"),
    path("envoyer/<str:kind>/<int:pk>/", v.send_email, name="send_email"),
    path("client/<int:pk>/", v.client_detail, name="client_detail"),
    path("client/<int:pk>/suivi/", v.interaction_add, name="interaction_add"),
    path("suivi/<int:pk>/fait/", v.interaction_done, name="interaction_done"),
    path("suivi/<int:pk>/supprimer/", v.interaction_delete, name="interaction_delete"),
    path("pdf/<str:kind>/<int:pk>/", v.piece_pdf, name="pdf"),
    path("compta/", v.compta_view, name="compta"),
    path("compta/recettes.csv", v.recettes_csv, name="recettes_csv"),
    path("rentabilite/", v.profitability_view, name="profitability"),
    path("parametres/", v.settings_view, name="settings"),
] + client_crud.urls("billing") + service_crud.urls("billing") + clause_crud.urls("billing") + expense_crud.urls("billing")
