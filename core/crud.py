"""Small generic CRUD layer so each model only declares fields, columns, sections and filters."""

from dataclasses import dataclass, field
from functools import reduce
import operator

from django import forms
from django.contrib import messages
from django.db import models
from django.db.models import ProtectedError, Q
from django.forms import modelform_factory
from django.shortcuts import redirect
from django.urls import path, reverse, reverse_lazy
from django.views.generic import CreateView, DeleteView, DetailView, ListView, UpdateView


def formfield_callback(db_field, **kwargs):
    if isinstance(db_field, models.DateTimeField):
        kwargs["widget"] = forms.DateTimeInput(attrs={"type": "datetime-local"}, format="%Y-%m-%dT%H:%M")
    elif isinstance(db_field, models.DateField):
        kwargs["widget"] = forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d")
    elif isinstance(db_field, models.TextField):
        kwargs["widget"] = forms.Textarea(attrs={"rows": 3})
    elif isinstance(db_field, models.ManyToManyField):
        kwargs["widget"] = forms.CheckboxSelectMultiple
    elif isinstance(db_field, models.FileField):
        kwargs["widget"] = forms.FileInput(attrs={"class": "dropzone-input"})
    return db_field.formfield(**kwargs)


def detail_rows(obj, exclude=()):
    """(label, value, is_file) for every concrete field of obj, for generic detail pages."""
    rows = []
    for f in obj._meta.get_fields():
        if f.auto_created or f.name in exclude or f.name in ("id", "extracted", "alphatango_data"):
            continue
        if f.many_to_many:
            val = ", ".join(str(o) for o in getattr(obj, f.name).all())
        elif f.choices:
            val = getattr(obj, f"get_{f.name}_display")()
        elif f.is_relation and not f.concrete:
            continue
        else:
            val = getattr(obj, f.name, None)
        if val in ("", None) or (isinstance(f, models.FileField) and not val):
            continue
        rows.append((f.verbose_name, val, isinstance(f, models.FileField)))
    return rows


@dataclass
class Crud:
    model: type
    name: str                       # url name prefix, e.g. "battery"
    fields: list
    columns: list                   # [(label, attr path)]
    title: str                      # plural label
    search: list = field(default_factory=list)
    filters: list = field(default_factory=list)  # field names filterable via ?field=value
    form_class: type = None
    detail_url: str = None          # url name for row link; default: detail if detail=True, else edit
    queryset_hook: object = None    # callable(qs) -> qs
    after_save: object = None       # callable(obj, form) -> list of info messages
    fieldsets: list = None          # [(section title, [fields])]; default: one section
    detail: bool = False            # generic detail page with file preview
    icon: str = "list"

    def get_form_class(self):
        return self.form_class or modelform_factory(self.model, fields=self.fields, formfield_callback=formfield_callback)

    def urls(self, app):
        cfg = self
        ns = lambda n: f"{app}:{cfg.name}_{n}"  # noqa: E731
        verbose = cfg.model._meta.verbose_name

        class Base:
            model = cfg.model

            def get_context_data(self, **kw):
                ctx = super().get_context_data(**kw)
                ctx.update(crud=cfg, title=cfg.title, verbose=verbose, icon=cfg.icon,
                           list_url=reverse(ns("list")), create_url=reverse(ns("create")))
                return ctx

        class List(Base, ListView):
            template_name = "core/crud_list.html"
            paginate_by = 50

            def get_template_names(self):
                return [f"{cfg.model._meta.app_label}/{cfg.name}_list.html", self.template_name]

            def get_queryset(self):
                qs = super().get_queryset()
                if cfg.queryset_hook:
                    qs = cfg.queryset_hook(qs)
                q = self.request.GET.get("q", "").strip()
                if q and cfg.search:
                    qs = qs.filter(reduce(operator.or_, (Q(**{f"{f}__icontains": q}) for f in cfg.search)))
                for f in cfg.filters:
                    v = self.request.GET.get(f)
                    if v:
                        qs = qs.filter(**{f: v})
                return qs.distinct()

            def get_context_data(self, **kw):
                ctx = super().get_context_data(**kw)
                filters = []
                for f in cfg.filters:
                    fld = cfg.model._meta.get_field(f)
                    if fld.choices:
                        opts = list(fld.choices)
                    elif fld.is_relation:
                        opts = [(o.pk, str(o)) for o in fld.related_model.objects.all()]
                    else:
                        continue
                    filters.append({"name": f, "label": fld.verbose_name, "options": opts,
                                    "current": self.request.GET.get(f, "")})
                row_url = cfg.detail_url or (ns("detail") if cfg.detail else ns("edit"))
                ctx.update(filters=filters, q=self.request.GET.get("q", ""), row_url=row_url,
                           total=self.get_queryset().count())
                return ctx

        class FormMixin(Base):
            template_name = "core/crud_form.html"

            def get_form_class(self):
                return cfg.get_form_class()

            def get_context_data(self, **kw):
                ctx = super().get_context_data(**kw)
                form = ctx["form"]
                sets = cfg.fieldsets or [("", list(form.fields))]
                used = {f for _, fs in sets for f in fs}
                rest = [f for f in form.fields if f not in used]
                sections = [(t, [form[f] for f in fs if f in form.fields]) for t, fs in sets]
                if rest:
                    sections.append(("Autres", [form[f] for f in rest]))
                ctx["sections"] = sections
                return ctx

            def form_valid(self, form):
                messages.success(self.request, f"{verbose.capitalize()} enregistré(e).")
                resp = super().form_valid(form)
                if cfg.after_save:
                    for msg in cfg.after_save(self.object, form):
                        messages.info(self.request, msg)
                return resp

            def get_success_url(self):
                nxt = self.request.GET.get("next")
                if nxt and nxt.startswith("/"):
                    return nxt
                return self.object.get_absolute_url()

        class Create(FormMixin, CreateView):
            def get_initial(self):
                init = super().get_initial()
                for k, v in self.request.GET.items():
                    if k in cfg.fields:
                        init[k] = v
                return init

        class Update(FormMixin, UpdateView):
            def get_context_data(self, **kw):
                ctx = super().get_context_data(**kw)
                ctx["delete_url"] = reverse(ns("delete"), args=[self.object.pk])
                if cfg.detail:
                    ctx["detail_link"] = reverse(ns("detail"), args=[self.object.pk])
                return ctx

        class Detail(Base, DetailView):
            template_name = "core/crud_detail.html"

            def get_context_data(self, **kw):
                ctx = super().get_context_data(**kw)
                o = self.object
                ctx.update(rows=detail_rows(o), edit_url=reverse(ns("edit"), args=[o.pk]),
                           delete_url=reverse(ns("delete"), args=[o.pk]),
                           files=[getattr(o, f.name) for f in o._meta.fields
                                  if isinstance(f, models.FileField) and getattr(o, f.name)],
                           extracted=getattr(o, "extracted", None))
                return ctx

        class Delete(Base, DeleteView):
            template_name = "core/crud_confirm_delete.html"
            success_url = reverse_lazy(ns("list"))

            def form_valid(self, form):
                try:
                    resp = super().form_valid(form)
                except ProtectedError:
                    messages.error(self.request, "Suppression impossible : des enregistrements liés existent (ex. vols).")
                    return redirect(reverse(ns("edit"), args=[self.object.pk]))
                messages.success(self.request, f"{verbose.capitalize()} supprimé(e).")
                return resp

        urls = [
            path(f"{cfg.name}/", List.as_view(), name=f"{cfg.name}_list"),
            path(f"{cfg.name}/ajouter/", Create.as_view(), name=f"{cfg.name}_create"),
            path(f"{cfg.name}/<int:pk>/modifier/", Update.as_view(), name=f"{cfg.name}_edit"),
            path(f"{cfg.name}/<int:pk>/supprimer/", Delete.as_view(), name=f"{cfg.name}_delete"),
        ]
        if cfg.detail:
            urls.append(path(f"{cfg.name}/<int:pk>/", Detail.as_view(), name=f"{cfg.name}_detail"))
        return urls
