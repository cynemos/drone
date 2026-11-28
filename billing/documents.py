"""PDF quotes and invoices (reportlab, embedded fonts) and Factur-X EN 16931 invoices (CII XML in a PDF/A-3)."""

import io
import os
import re
from decimal import Decimal
from xml.sax.saxutils import escape

import reportlab
from reportlab.lib import colors
from reportlab.lib.enums import TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from compliance.models import OperatorProfile

from .models import UNIT_CODES, VAT_MENTION, FiscalSettings, Invoice, money

INK = colors.HexColor("#0b1220")
CYAN = colors.HexColor("#00b8d9")
GREY = colors.HexColor("#5b6b82")
LIGHT = colors.HexColor("#eef3f8")

_fonts = False


def _register_fonts():
    """Bitstream Vera ships with reportlab: embedded TrueType fonts, needed for PDF/A."""
    global _fonts
    if _fonts:
        return
    d = os.path.join(os.path.dirname(reportlab.__file__), "fonts")
    pdfmetrics.registerFont(TTFont("Vera", os.path.join(d, "Vera.ttf")))
    pdfmetrics.registerFont(TTFont("VeraBd", os.path.join(d, "VeraBd.ttf")))
    pdfmetrics.registerFont(TTFont("VeraIt", os.path.join(d, "VeraIt.ttf")))
    pdfmetrics.registerFontFamily("Vera", normal="Vera", bold="VeraBd", italic="VeraIt", boldItalic="VeraBd")
    _fonts = True


def eur(v):
    s = f"{money(v):,.2f}".replace(",", " ").replace(".", ",")
    return f"{s} €"


def qty(v):
    v = Decimal(v or 0).normalize()
    return f"{v:f}".replace(".", ",")


def split_address(text):
    """'1 RUE X\\n75000 PARIS FRANCE' -> ('1 RUE X', '75000', 'PARIS')."""
    t = " ".join((text or "").split())
    m = re.search(r"\b(\d{5})\s+([^,\n]+?)(?:\s+FRANCE)?$", t, re.I)
    if not m:
        return t, "", ""
    return t[:m.start()].strip(" ,"), m.group(1), m.group(2).strip()


def seller():
    op = OperatorProfile.get()
    line, postcode, city = split_address(op.address)
    legal = op.legal_name or op.pilot_name
    return {
        "trade": op.trade_name or "CYNEPROD", "legal": f"{legal} EI" if legal else "Entrepreneur individuel",
        "siret": op.siret, "siren": op.siren or (op.siret[:9] if op.siret else ""), "naf": op.naf,
        "line": line, "postcode": postcode, "city": city, "email": op.email, "phone": op.phone, "web": op.website,
    }


# ------------------------------------------------------------------ PDF

def render_pdf(piece, kind_label, draft=False):
    """Quote or invoice as PDF bytes."""
    _register_fonts()
    fs = FiscalSettings.get()
    s = seller()
    buf = io.BytesIO()
    is_invoice = isinstance(piece, Invoice)
    number = piece.number or "BROUILLON"

    st = {
        "small": ParagraphStyle("s", fontName="Vera", fontSize=8, leading=10.5, textColor=GREY),
        "body": ParagraphStyle("b", fontName="Vera", fontSize=9, leading=12, textColor=INK),
        "label": ParagraphStyle("l", fontName="VeraBd", fontSize=7, leading=9, textColor=CYAN),
        "right": ParagraphStyle("r", fontName="Vera", fontSize=9, leading=12, textColor=INK, alignment=TA_RIGHT),
    }

    def p(text, style="body"):
        return Paragraph(text, st[style])

    def header(canvas, doc):
        w, h = A4
        canvas.saveState()
        canvas.setFillColor(INK)
        canvas.rect(0, h - 34 * mm, w, 34 * mm, stroke=0, fill=1)
        canvas.setFillColor(CYAN)
        canvas.rect(0, h - 35.2 * mm, w, 1.2 * mm, stroke=0, fill=1)
        canvas.setFont("VeraBd", 24)
        canvas.setFillColor(colors.white)
        canvas.drawString(18 * mm, h - 20 * mm, "CYNE")
        canvas.setFillColor(CYAN)
        canvas.drawString(18 * mm + pdfmetrics.stringWidth("CYNE", "VeraBd", 24), h - 20 * mm, "PROD")
        canvas.setFont("Vera", 8)
        canvas.setFillColor(colors.HexColor("#9fb3c8"))
        canvas.drawString(18 * mm, h - 26 * mm, "Prises de vues aériennes par drone · production vidéo")
        canvas.setFont("VeraBd", 18)
        canvas.setFillColor(colors.white)
        canvas.drawRightString(w - 18 * mm, h - 18 * mm, kind_label.upper())
        canvas.setFont("Vera", 10)
        canvas.setFillColor(CYAN)
        canvas.drawRightString(w - 18 * mm, h - 25 * mm, f"N° {number}")
        if draft:
            canvas.setFont("VeraBd", 70)
            canvas.setFillColor(colors.Color(0.85, 0.1, 0.1, alpha=0.12))
            canvas.translate(w / 2, h / 2)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, "BROUILLON")
            canvas.rotate(-35)
            canvas.translate(-w / 2, -h / 2)
        canvas.setFont("Vera", 7)
        canvas.setFillColor(GREY)
        legal = f"{s['trade']} · {s['legal']} · SIRET {s['siret'] or '—'} · {VAT_MENTION}"
        canvas.drawCentredString(w / 2, 10 * mm, legal)
        canvas.drawRightString(w - 18 * mm, 10 * mm, f"{doc.page}")
        canvas.restoreState()

    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=18 * mm, rightMargin=18 * mm, topMargin=44 * mm,
                            bottomMargin=20 * mm, title=f"{kind_label} {number}", author=s["trade"],
                            subject=piece.subject, creator="CYNEPROD Moteur !")
    story = []

    seller_html = (f"<b>{escape(s['trade'])}</b><br/>{escape(s['legal'])}<br/>{escape(s['line'])}<br/>"
                   f"{escape(s['postcode'])} {escape(s['city'])}<br/>SIRET {escape(s['siret'] or '—')}"
                   + (f"<br/>{escape(s['email'])}" if s["email"] else "") + (f" · {escape(s['phone'])}" if s["phone"] else ""))
    c = piece.client
    client_html = f"<b>{escape(c.name)}</b>" + "".join(f"<br/>{escape(x)}" for x in [c.contact] + c.address_lines if x)
    if c.siret:
        client_html += f"<br/>SIRET {escape(c.siret)}"
    if c.vat_number:
        client_html += f"<br/>TVA {escape(c.vat_number)}"
    t = Table([[p("ÉMETTEUR", "label"), p("CLIENT", "label")], [p(seller_html), p(client_html)]],
              colWidths=[87 * mm, 87 * mm])
    t.setStyle(TableStyle([("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (1, 0), (1, 1), LIGHT),
                           ("LEFTPADDING", (0, 0), (-1, -1), 6), ("TOPPADDING", (0, 0), (-1, -1), 4)]))
    story += [t, Spacer(1, 6 * mm)]

    meta = [("Date", piece.date.strftime("%d/%m/%Y"))]
    if is_invoice:
        if piece.service_date:
            meta.append(("Prestation", piece.service_date.strftime("%d/%m/%Y")))
        if piece.due_date and piece.kind == Invoice.Kind.INVOICE:
            meta.append(("Échéance", piece.due_date.strftime("%d/%m/%Y")))
        if piece.quote:
            meta.append(("Devis", piece.quote.number))
        if piece.credited:
            meta.append(("Avoir sur facture", piece.credited.number))
    else:
        meta.append(("Valable jusqu'au", piece.valid_until.strftime("%d/%m/%Y") if piece.valid_until else "—"))
    if piece.mission:
        meta.append(("Mission", piece.mission.reference))
    mt = Table([[p(k.upper(), "label") for k, _ in meta], [p(f"<b>{escape(v)}</b>") for _, v in meta]])
    mt.setStyle(TableStyle([("LINEBELOW", (0, 1), (-1, 1), 0.5, LIGHT), ("LEFTPADDING", (0, 0), (-1, -1), 0)]))
    story += [mt, Spacer(1, 4 * mm), p(f"<b>Objet :</b> {escape(piece.subject)}"), Spacer(1, 4 * mm)]

    rows = [[p("<b>Désignation</b>"), p("<b>Qté</b>", "right"), p("<b>Unité</b>"), p("<b>P.U.</b>", "right"),
             p("<b>Montant</b>", "right")]]
    for ln in piece.lines.all():
        rows.append([p(escape(ln.description)), p(qty(ln.quantity), "right"), p(ln.get_unit_display()),
                     p(eur(ln.unit_price), "right"), p(eur(ln.total), "right")])
    lt = Table(rows, colWidths=[80 * mm, 14 * mm, 30 * mm, 25 * mm, 25 * mm], repeatRows=1)
    lt.setStyle(TableStyle([("BACKGROUND", (0, 0), (-1, 0), LIGHT), ("LINEBELOW", (0, 0), (-1, -1), 0.4, LIGHT),
                            ("VALIGN", (0, 0), (-1, -1), "TOP"), ("TOPPADDING", (0, 0), (-1, -1), 5),
                            ("BOTTOMPADDING", (0, 0), (-1, -1), 5)]))
    story += [lt, Spacer(1, 4 * mm)]

    total_label = "Montant de l'avoir" if is_invoice and piece.kind == Invoice.Kind.CREDIT else (
        "Net à payer" if is_invoice else "Total")
    tt = Table([[p("Total HT"), p(eur(piece.total), "right")],
                [p("TVA"), p("0,00 €", "right")],
                [p(f'<font color="white"><b>{total_label}</b></font>'),
                 p(f'<font color="white" size="11"><b>{eur(piece.total)}</b></font>', "right")]],
               colWidths=[45 * mm, 35 * mm], hAlign="RIGHT")
    tt.setStyle(TableStyle([("BACKGROUND", (0, 2), (-1, 2), INK), ("LINEABOVE", (0, 2), (-1, 2), 1.2, CYAN),
                            ("TOPPADDING", (0, 2), (-1, 2), 6), ("BOTTOMPADDING", (0, 2), (-1, 2), 6)]))
    story += [tt, Spacer(1, 2 * mm), p(f"<i>{VAT_MENTION}</i>", "right"), Spacer(1, 6 * mm)]

    if piece.notes:
        story += [p("REMARQUES", "label"), p(escape(piece.notes).replace("\n", "<br/>")), Spacer(1, 4 * mm)]
    if is_invoice and piece.kind == Invoice.Kind.INVOICE:
        pay = f"Paiement à réception, au plus tard le {piece.due_date:%d/%m/%Y}." if piece.due_date else "Paiement à réception."
        if fs.iban:
            pay += f"<br/>Virement : IBAN <b>{escape(fs.iban)}</b>" + (f" · BIC {escape(fs.bic)}" if fs.bic else "") + (
                f" · {escape(fs.bank)}" if fs.bank else "")
        story += [p("RÈGLEMENT", "label"), p(pay), Spacer(1, 2 * mm), p(escape(fs.late_terms), "small")]
    elif not is_invoice:
        story += [p("ACCEPTATION", "label"),
                  p("Devis gratuit. Bon pour accord : date, signature et mention « bon pour accord »."),
                  Spacer(1, 16 * mm), p("Date et signature du client :", "small")]
    if fs.footer:
        story += [Spacer(1, 4 * mm), p(escape(fs.footer), "small")]
    doc.build(story, onFirstPage=header, onLaterPages=header)
    return buf.getvalue()


# ------------------------------------------------------------------ Factur-X

def _d(day):
    return f'<udt:DateTimeString format="102">{day:%Y%m%d}</udt:DateTimeString>'


def _x(v):
    return escape(str(v or ""))


def cii_xml(inv):
    """EN 16931 (Factur-X profile EN16931) CII XML, VAT category E (franchise en base, art. 293 B CGI)."""
    s = seller()
    c = inv.client
    total = f"{inv.total:.2f}"
    fs = FiscalSettings.get()
    type_code = "381" if inv.kind == Invoice.Kind.CREDIT else "380"
    lines = []
    for i, ln in enumerate(inv.lines.all(), 1):
        lines.append(f"""<ram:IncludedSupplyChainTradeLineItem>
<ram:AssociatedDocumentLineDocument><ram:LineID>{i}</ram:LineID></ram:AssociatedDocumentLineDocument>
<ram:SpecifiedTradeProduct><ram:Name>{_x(ln.description)}</ram:Name></ram:SpecifiedTradeProduct>
<ram:SpecifiedLineTradeAgreement><ram:NetPriceProductTradePrice><ram:ChargeAmount>{ln.unit_price:.2f}</ram:ChargeAmount></ram:NetPriceProductTradePrice></ram:SpecifiedLineTradeAgreement>
<ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="{UNIT_CODES.get(ln.unit, 'C62')}">{ln.quantity:.2f}</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>
<ram:SpecifiedLineTradeSettlement>
<ram:ApplicableTradeTax><ram:TypeCode>VAT</ram:TypeCode><ram:CategoryCode>E</ram:CategoryCode><ram:RateApplicablePercent>0</ram:RateApplicablePercent></ram:ApplicableTradeTax>
<ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>{ln.total:.2f}</ram:LineTotalAmount></ram:SpecifiedTradeSettlementLineMonetarySummation>
</ram:SpecifiedLineTradeSettlement>
</ram:IncludedSupplyChainTradeLineItem>""")

    def address(line, postcode, city, country):
        return (f"<ram:PostalTradeAddress>" + (f"<ram:PostcodeCode>{_x(postcode)}</ram:PostcodeCode>" if postcode else "")
                + (f"<ram:LineOne>{_x(line)}</ram:LineOne>" if line else "")
                + (f"<ram:CityName>{_x(city)}</ram:CityName>" if city else "")
                + f"<ram:CountryID>{_x(country or 'FR')}</ram:CountryID></ram:PostalTradeAddress>")

    seller_xml = (f"<ram:SellerTradeParty><ram:Name>{_x(s['trade'])}</ram:Name>"
                  + (f'<ram:SpecifiedLegalOrganization><ram:ID schemeID="0002">{_x(s["siren"])}</ram:ID>'
                     f"<ram:TradingBusinessName>{_x(s['legal'])}</ram:TradingBusinessName></ram:SpecifiedLegalOrganization>"
                     if s["siren"] else "")
                  + address(s["line"], s["postcode"], s["city"], "FR")
                  + (f'<ram:URIUniversalCommunication><ram:URIID schemeID="EM">{_x(s["email"])}</ram:URIID></ram:URIUniversalCommunication>'
                     if s["email"] else "")
                  + (f'<ram:SpecifiedTaxRegistration><ram:ID schemeID="FC">{_x(s["siren"])}</ram:ID></ram:SpecifiedTaxRegistration>'
                     if s["siren"] else "")
                  + "</ram:SellerTradeParty>")
    siren = re.sub(r"\D", "", c.siret)[:9]
    buyer_xml = (f"<ram:BuyerTradeParty><ram:Name>{_x(c.name)}</ram:Name>"
                 + (f'<ram:SpecifiedLegalOrganization><ram:ID schemeID="0002">{siren}</ram:ID></ram:SpecifiedLegalOrganization>'
                    if len(siren) == 9 else "")
                 + address(c.address, c.postcode, c.city, c.country)
                 + (f'<ram:URIUniversalCommunication><ram:URIID schemeID="EM">{_x(c.email)}</ram:URIID></ram:URIUniversalCommunication>'
                    if c.email else "")
                 + (f'<ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">{_x(c.vat_number)}</ram:ID></ram:SpecifiedTaxRegistration>'
                    if c.vat_number else "")
                 + "</ram:BuyerTradeParty>")
    iban = re.sub(r"\s", "", fs.iban)
    means = (f"<ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>58</ram:TypeCode>"
             f"<ram:PayeePartyCreditorFinancialAccount><ram:IBANID>{_x(iban)}</ram:IBANID></ram:PayeePartyCreditorFinancialAccount>"
             f"</ram:SpecifiedTradeSettlementPaymentMeans>" if iban else
             "<ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>1</ram:TypeCode></ram:SpecifiedTradeSettlementPaymentMeans>")
    terms = ""
    if inv.kind == Invoice.Kind.INVOICE:
        terms = (f"<ram:SpecifiedTradePaymentTerms><ram:Description>{_x(fs.late_terms[:500])}</ram:Description>"
                 + (f"<ram:DueDateDateTime>{_d(inv.due_date)}</ram:DueDateDateTime>" if inv.due_date else "")
                 + "</ram:SpecifiedTradePaymentTerms>")
    ref = (f"<ram:InvoiceReferencedDocument><ram:IssuerAssignedID>{_x(inv.credited.number)}</ram:IssuerAssignedID>"
           f"<ram:FormattedIssueDateTime><qdt:DateTimeString format=\"102\">{inv.credited.date:%Y%m%d}</qdt:DateTimeString>"
           f"</ram:FormattedIssueDateTime></ram:InvoiceReferencedDocument>" if inv.credited else "")
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rsm:CrossIndustryInvoice xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100" xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100" xmlns:qdt="urn:un:unece:uncefact:data:standard:QualifiedDataType:100" xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100">
<rsm:ExchangedDocumentContext><ram:GuidelineSpecifiedDocumentContextParameter><ram:ID>urn:cen.eu:en16931:2017</ram:ID></ram:GuidelineSpecifiedDocumentContextParameter></rsm:ExchangedDocumentContext>
<rsm:ExchangedDocument><ram:ID>{_x(inv.number)}</ram:ID><ram:TypeCode>{type_code}</ram:TypeCode><ram:IssueDateTime>{_d(inv.date)}</ram:IssueDateTime>
<ram:IncludedNote><ram:Content>{VAT_MENTION}</ram:Content><ram:SubjectCode>REG</ram:SubjectCode></ram:IncludedNote>
<ram:IncludedNote><ram:Content>{_x(inv.subject)}</ram:Content><ram:SubjectCode>AAI</ram:SubjectCode></ram:IncludedNote></rsm:ExchangedDocument>
<rsm:SupplyChainTradeTransaction>
{''.join(lines)}
<ram:ApplicableHeaderTradeAgreement>{seller_xml}{buyer_xml}</ram:ApplicableHeaderTradeAgreement>
<ram:ApplicableHeaderTradeDelivery><ram:ActualDeliverySupplyChainEvent><ram:OccurrenceDateTime>{_d(inv.service_date or inv.date)}</ram:OccurrenceDateTime></ram:ActualDeliverySupplyChainEvent></ram:ApplicableHeaderTradeDelivery>
<ram:ApplicableHeaderTradeSettlement><ram:PaymentReference>{_x(inv.number)}</ram:PaymentReference><ram:InvoiceCurrencyCode>EUR</ram:InvoiceCurrencyCode>
{means}
<ram:ApplicableTradeTax><ram:CalculatedAmount>0.00</ram:CalculatedAmount><ram:TypeCode>VAT</ram:TypeCode><ram:ExemptionReason>{VAT_MENTION}</ram:ExemptionReason><ram:BasisAmount>{total}</ram:BasisAmount><ram:CategoryCode>E</ram:CategoryCode><ram:ExemptionReasonCode>VATEX-FR-FRANCHISE</ram:ExemptionReasonCode><ram:RateApplicablePercent>0</ram:RateApplicablePercent></ram:ApplicableTradeTax>
{terms}
<ram:SpecifiedTradeSettlementHeaderMonetarySummation><ram:LineTotalAmount>{total}</ram:LineTotalAmount><ram:TaxBasisTotalAmount>{total}</ram:TaxBasisTotalAmount><ram:TaxTotalAmount currencyID="EUR">0.00</ram:TaxTotalAmount><ram:GrandTotalAmount>{total}</ram:GrandTotalAmount><ram:DuePayableAmount>{total}</ram:DuePayableAmount></ram:SpecifiedTradeSettlementHeaderMonetarySummation>
{ref}
</ram:ApplicableHeaderTradeSettlement>
</rsm:SupplyChainTradeTransaction>
</rsm:CrossIndustryInvoice>""".encode("utf-8")


def _add_output_intent(pdf_bytes):
    """PDF/A needs an output intent: sRGB ICC profile generated by Pillow (no external file)."""
    from PIL import ImageCms
    from pypdf import PdfReader, PdfWriter
    from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, StreamObject, TextStringObject

    icc = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
    writer = PdfWriter(clone_from=PdfReader(io.BytesIO(pdf_bytes)))
    stream = StreamObject()
    stream._data = icc
    stream[NameObject("/N")] = NumberObject(3)
    intent = DictionaryObject({
        NameObject("/Type"): NameObject("/OutputIntent"), NameObject("/S"): NameObject("/GTS_PDFA1"),
        NameObject("/OutputConditionIdentifier"): TextStringObject("sRGB IEC61966-2.1"),
        NameObject("/Info"): TextStringObject("sRGB"),
        NameObject("/DestOutputProfile"): writer._add_object(stream),
    })
    writer._root_object[NameObject("/OutputIntents")] = ArrayObject([writer._add_object(intent)])
    out = io.BytesIO()
    writer.write(out)
    return out.getvalue()


def facturx_pdf(inv):
    """Issued invoice: visual PDF + embedded factur-x.xml (XSD-checked), PDF/A-3 metadata."""
    from facturx import generate_from_binary

    pdf = _add_output_intent(render_pdf(inv, "Avoir" if inv.kind == Invoice.Kind.CREDIT else "Facture"))
    s = seller()
    meta = {"author": s["trade"], "keywords": "Factur-X, facture", "title": f"{s['trade']} : facture {inv.number}",
            "subject": f"Facture {inv.number} du {inv.date:%d/%m/%Y} émise par {s['trade']}"}
    return generate_from_binary(pdf, cii_xml(inv), flavor="factur-x", level="en16931", check_xsd=True,
                                pdf_metadata=meta, lang="fr-FR")


def store_facturx(inv):
    from django.core.files.base import ContentFile

    data = facturx_pdf(inv)
    inv.pdf.save(f"{inv.number}.pdf", ContentFile(data), save=False)
    inv.save(update_fields=["pdf"])
    return data

