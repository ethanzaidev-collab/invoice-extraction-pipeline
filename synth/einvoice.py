"""The data of a synthetic invoice as an e-invoice in the European standard form (EN 16931).

``cii`` is the form inside ZUGFeRD and Factur-X files, ``ubl`` the other one, used here for a
plain XRechnung. The tests check both against the official schemas and business rules.
"""

from __future__ import annotations

import io
from decimal import Decimal
from xml.sax.saxutils import escape

import pikepdf

from synth.invoices import Invoice, Tax
from synth.world import BUYER

CII_PROFILE = "urn:cen.eu:en16931:2017"
UBL_PROFILE = "urn:cen.eu:en16931:2017#compliant#urn:xeinkauf.de:kosit:xrechnung_3.0"
CII_SPACES = ('xmlns:rsm="urn:un:unece:uncefact:data:standard:CrossIndustryInvoice:100" xmlns:ram="urn:un:unece:uncefact:data:standard:ReusableAggregateBusinessInformationEntity:100" '
              'xmlns:udt="urn:un:unece:uncefact:data:standard:UnqualifiedDataType:100"')
UBL_SPACES = ('xmlns:cac="urn:oasis:names:specification:ubl:schema:xsd:CommonAggregateComponents-2" '
              'xmlns:cbc="urn:oasis:names:specification:ubl:schema:xsd:CommonBasicComponents-2"')


def _m(value: Decimal) -> str:
    return f"{value or Decimal(0):.2f}"  # never -0.00


def _n(value: Decimal) -> str:
    return f"{value.normalize():f}" if value else "0"


def _category(tax: Tax | Decimal) -> str:
    return "S" if (tax.rate if isinstance(tax, Tax) else tax) else "Z"


def _main(inv: Invoice) -> Decimal:
    """The rate at which discount and freight are taxed, see invoices.build."""
    rates = [Decimal(r) for r in inv.vendor.tax_rates]
    return rates[0] if any(t.rate == rates[0] for t in inv.taxes) else inv.taxes[0].rate


def _vat(inv: Invoice) -> str:
    """Tax numbers outside the EU form have no country in front."""
    return inv.vendor.tax_id


def cii(inv: Invoice, account: str | None = None) -> bytes:
    """Cross Industry Invoice. ``account`` replaces the bank account, for a file whose data and page differ."""
    v, sign, cur = inv.vendor, -1 if inv.is_credit else 1, inv.currency
    date = lambda d: f'<udt:DateTimeString format="102">{d:%Y%m%d}</udt:DateTimeString>'
    lines = "".join(f"""<ram:IncludedSupplyChainTradeLineItem><ram:AssociatedDocumentLineDocument><ram:LineID>{i}</ram:LineID></ram:AssociatedDocumentLineDocument>
<ram:SpecifiedTradeProduct><ram:Name>{escape(x.description)}</ram:Name></ram:SpecifiedTradeProduct>
<ram:SpecifiedLineTradeAgreement><ram:NetPriceProductTradePrice><ram:ChargeAmount>{_m(x.unit_price)}</ram:ChargeAmount></ram:NetPriceProductTradePrice></ram:SpecifiedLineTradeAgreement>
<ram:SpecifiedLineTradeDelivery><ram:BilledQuantity unitCode="C62">{_n(x.quantity * sign)}</ram:BilledQuantity></ram:SpecifiedLineTradeDelivery>
<ram:SpecifiedLineTradeSettlement><ram:ApplicableTradeTax><ram:TypeCode>VAT</ram:TypeCode><ram:CategoryCode>{_category(x.tax_rate)}</ram:CategoryCode><ram:RateApplicablePercent>{_n(x.tax_rate)}</ram:RateApplicablePercent></ram:ApplicableTradeTax>
<ram:SpecifiedTradeSettlementLineMonetarySummation><ram:LineTotalAmount>{_m(x.amount * sign)}</ram:LineTotalAmount></ram:SpecifiedTradeSettlementLineMonetarySummation></ram:SpecifiedLineTradeSettlement></ram:IncludedSupplyChainTradeLineItem>
""" for i, x in enumerate(inv.lines, 1))
    taxes = "".join(f"""<ram:ApplicableTradeTax><ram:CalculatedAmount>{_m(t.amount * sign)}</ram:CalculatedAmount><ram:TypeCode>VAT</ram:TypeCode><ram:BasisAmount>{_m(t.base * sign)}</ram:BasisAmount><ram:CategoryCode>{_category(t)}</ram:CategoryCode><ram:RateApplicablePercent>{_n(t.rate)}</ram:RateApplicablePercent></ram:ApplicableTradeTax>
""" for t in inv.taxes)
    discount, shipping = (inv.discount or Decimal(0)) * sign, (inv.shipping or Decimal(0)) * sign
    extra = "".join(f"""<ram:SpecifiedTradeAllowanceCharge><ram:ChargeIndicator><udt:Indicator>{flag}</udt:Indicator></ram:ChargeIndicator><ram:ActualAmount>{_m(amount)}</ram:ActualAmount><ram:Reason>{reason}</ram:Reason><ram:CategoryTradeTax><ram:TypeCode>VAT</ram:TypeCode><ram:CategoryCode>{_category(_main(inv))}</ram:CategoryCode><ram:RateApplicablePercent>{_n(_main(inv))}</ram:RateApplicablePercent></ram:CategoryTradeTax></ram:SpecifiedTradeAllowanceCharge>
""" for flag, amount, reason in (("false", discount, "Discount"), ("true", shipping, "Freight")) if amount)
    net = (inv.subtotal - (inv.discount or 0) + (inv.shipping or 0)) * sign
    terms = f"<ram:SpecifiedTradePaymentTerms><ram:DueDateDateTime>{date(inv.due_date)}</ram:DueDateDateTime></ram:SpecifiedTradePaymentTerms>" if inv.due_date else ""
    order = f"<ram:BuyerOrderReferencedDocument><ram:IssuerAssignedID>{escape(inv.po_number)}</ram:IssuerAssignedID></ram:BuyerOrderReferencedDocument>" if inv.po_number else ""
    place = lambda street, town, country: f"<ram:PostalTradeAddress><ram:PostcodeCode>00000</ram:PostcodeCode><ram:LineOne>{escape(street)}</ram:LineOne><ram:CityName>{escape(town)}</ram:CityName><ram:CountryID>{country}</ram:CountryID></ram:PostalTradeAddress>"
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<rsm:CrossIndustryInvoice {CII_SPACES}>
<rsm:ExchangedDocumentContext><ram:GuidelineSpecifiedDocumentContextParameter><ram:ID>{CII_PROFILE}</ram:ID></ram:GuidelineSpecifiedDocumentContextParameter></rsm:ExchangedDocumentContext>
<rsm:ExchangedDocument><ram:ID>{escape(inv.number)}</ram:ID><ram:TypeCode>{381 if inv.is_credit else 380}</ram:TypeCode><ram:IssueDateTime>{date(inv.issue_date)}</ram:IssueDateTime></rsm:ExchangedDocument>
<rsm:SupplyChainTradeTransaction>
{lines}<ram:ApplicableHeaderTradeAgreement>
<ram:SellerTradeParty><ram:Name>{escape(v.name)}</ram:Name>{place(v.address[0], v.address[1], v.country)}<ram:SpecifiedTaxRegistration><ram:ID schemeID="VA">{escape(_vat(inv))}</ram:ID></ram:SpecifiedTaxRegistration></ram:SellerTradeParty>
<ram:BuyerTradeParty><ram:Name>{escape(BUYER['name'])}</ram:Name>{place(BUYER['address'][0], BUYER['address'][1], 'US')}</ram:BuyerTradeParty>
{order}</ram:ApplicableHeaderTradeAgreement>
<ram:ApplicableHeaderTradeDelivery><ram:ActualDeliverySupplyChainEvent><ram:OccurrenceDateTime>{date(inv.issue_date)}</ram:OccurrenceDateTime></ram:ActualDeliverySupplyChainEvent></ram:ApplicableHeaderTradeDelivery>
<ram:ApplicableHeaderTradeSettlement><ram:InvoiceCurrencyCode>{cur}</ram:InvoiceCurrencyCode>
<ram:SpecifiedTradeSettlementPaymentMeans><ram:TypeCode>30</ram:TypeCode><ram:PayeePartyCreditorFinancialAccount><ram:IBANID>{account or inv.bank_account}</ram:IBANID></ram:PayeePartyCreditorFinancialAccount></ram:SpecifiedTradeSettlementPaymentMeans>
{taxes}{extra}{terms}<ram:SpecifiedTradeSettlementHeaderMonetarySummation><ram:LineTotalAmount>{_m(inv.subtotal * sign)}</ram:LineTotalAmount><ram:ChargeTotalAmount>{_m(shipping)}</ram:ChargeTotalAmount><ram:AllowanceTotalAmount>{_m(discount)}</ram:AllowanceTotalAmount><ram:TaxBasisTotalAmount>{_m(net)}</ram:TaxBasisTotalAmount><ram:TaxTotalAmount currencyID="{cur}">{_m(inv.tax_total * sign)}</ram:TaxTotalAmount><ram:GrandTotalAmount>{_m(inv.total * sign)}</ram:GrandTotalAmount><ram:DuePayableAmount>{_m(inv.total * sign)}</ram:DuePayableAmount></ram:SpecifiedTradeSettlementHeaderMonetarySummation>
</ram:ApplicableHeaderTradeSettlement></rsm:SupplyChainTradeTransaction></rsm:CrossIndustryInvoice>
""".encode()


def ubl(inv: Invoice) -> bytes:
    """Universal Business Language, as an XRechnung."""
    v, sign, cur = inv.vendor, -1 if inv.is_credit else 1, inv.currency
    root, many = ("CreditNote", "CreditedQuantity") if inv.is_credit else ("Invoice", "InvoicedQuantity")
    money = lambda tag, value: f'<cbc:{tag} currencyID="{cur}">{_m(value)}</cbc:{tag}>'
    tax = lambda tag, rate: f"<cac:{tag}><cbc:ID>{_category(rate)}</cbc:ID><cbc:Percent>{_n(rate)}</cbc:Percent><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:{tag}>"
    place = lambda street, town, country: f"<cac:PostalAddress><cbc:StreetName>{escape(street)}</cbc:StreetName><cbc:CityName>{escape(town)}</cbc:CityName><cbc:PostalZone>00000</cbc:PostalZone><cac:Country><cbc:IdentificationCode>{country}</cbc:IdentificationCode></cac:Country></cac:PostalAddress>"
    lines = "".join(f"""<cac:{root}Line><cbc:ID>{i}</cbc:ID><cbc:{many} unitCode="C62">{_n(x.quantity * sign)}</cbc:{many}>{money('LineExtensionAmount', x.amount * sign)}
<cac:Item><cbc:Name>{escape(x.description)}</cbc:Name>{tax('ClassifiedTaxCategory', x.tax_rate)}</cac:Item><cac:Price>{money('PriceAmount', x.unit_price)}</cac:Price></cac:{root}Line>
""" for i, x in enumerate(inv.lines, 1))
    discount, shipping = (inv.discount or Decimal(0)) * sign, (inv.shipping or Decimal(0)) * sign
    extra = "".join(f"<cac:AllowanceCharge><cbc:ChargeIndicator>{flag}</cbc:ChargeIndicator><cbc:AllowanceChargeReason>{reason}</cbc:AllowanceChargeReason>{money('Amount', amount)}{tax('TaxCategory', _main(inv))}</cac:AllowanceCharge>\n"
                    for flag, amount, reason in (("false", discount, "Discount"), ("true", shipping, "Freight")) if amount)
    net = (inv.subtotal - (inv.discount or 0) + (inv.shipping or 0)) * sign
    subtotals = "".join(f"<cac:TaxSubtotal>{money('TaxableAmount', t.base * sign)}{money('TaxAmount', t.amount * sign)}{tax('TaxCategory', t.rate)}</cac:TaxSubtotal>" for t in inv.taxes)
    due = f"<cbc:DueDate>{inv.due_date}</cbc:DueDate>" if inv.due_date and not inv.is_credit else ""
    order = f"<cac:OrderReference><cbc:ID>{escape(inv.po_number)}</cbc:ID></cac:OrderReference>" if inv.po_number else ""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<{root} xmlns="urn:oasis:names:specification:ubl:schema:xsd:{root}-2" {UBL_SPACES}>
<cbc:CustomizationID>{UBL_PROFILE}</cbc:CustomizationID><cbc:ProfileID>urn:fdc:peppol.eu:2017:poacc:billing:01:1.0</cbc:ProfileID>
<cbc:ID>{escape(inv.number)}</cbc:ID><cbc:IssueDate>{inv.issue_date}</cbc:IssueDate>{due}<cbc:{root}TypeCode>{381 if inv.is_credit else 380}</cbc:{root}TypeCode><cbc:DocumentCurrencyCode>{cur}</cbc:DocumentCurrencyCode><cbc:BuyerReference>QF-0031</cbc:BuyerReference>{order}
<cac:AccountingSupplierParty><cac:Party><cbc:EndpointID schemeID="EM">billing@{v.domain}</cbc:EndpointID>{place(v.address[0], v.address[1], v.country)}<cac:PartyTaxScheme><cbc:CompanyID>{escape(_vat(inv))}</cbc:CompanyID><cac:TaxScheme><cbc:ID>VAT</cbc:ID></cac:TaxScheme></cac:PartyTaxScheme><cac:PartyLegalEntity><cbc:RegistrationName>{escape(v.name)}</cbc:RegistrationName></cac:PartyLegalEntity><cac:Contact><cbc:Name>Billing</cbc:Name><cbc:Telephone>+00 000 5550100</cbc:Telephone><cbc:ElectronicMail>billing@{v.domain}</cbc:ElectronicMail></cac:Contact></cac:Party></cac:AccountingSupplierParty>
<cac:AccountingCustomerParty><cac:Party><cbc:EndpointID schemeID="EM">{BUYER['email']}</cbc:EndpointID>{place(BUYER['address'][0], BUYER['address'][1], 'US')}<cac:PartyLegalEntity><cbc:RegistrationName>{escape(BUYER['name'])}</cbc:RegistrationName></cac:PartyLegalEntity></cac:Party></cac:AccountingCustomerParty>
<cac:Delivery><cbc:ActualDeliveryDate>{inv.issue_date}</cbc:ActualDeliveryDate></cac:Delivery>
<cac:PaymentMeans><cbc:PaymentMeansCode>58</cbc:PaymentMeansCode><cac:PayeeFinancialAccount><cbc:ID>{inv.bank_account}</cbc:ID></cac:PayeeFinancialAccount></cac:PaymentMeans>
{extra}<cac:TaxTotal>{money('TaxAmount', inv.tax_total * sign)}{subtotals}</cac:TaxTotal>
<cac:LegalMonetaryTotal>{money('LineExtensionAmount', inv.subtotal * sign)}{money('TaxExclusiveAmount', net)}{money('TaxInclusiveAmount', inv.total * sign)}{money('AllowanceTotalAmount', discount)}{money('ChargeTotalAmount', shipping)}{money('PayableAmount', inv.total * sign)}</cac:LegalMonetaryTotal>
{lines}</{root}>
""".encode()


def attach(pdf: bytes, data: bytes, name: str = "factur-x.xml") -> bytes:
    """A PDF that carries the data. It is not a full PDF/A-3 file, which readers of the data do not mind."""
    with pikepdf.open(io.BytesIO(pdf)) as file:
        spec = pikepdf.AttachedFileSpec(file, data, filename=name, mime_type="text/xml", relationship=pikepdf.Name.Alternative, creation_date="", mod_date="")
        file.attachments[name] = spec
        file.Root.AF = pikepdf.Array([spec.obj])
        out = io.BytesIO()
        file.save(out, deterministic_id=True, compress_streams=True, object_stream_mode=pikepdf.ObjectStreamMode.generate)
        return out.getvalue()
