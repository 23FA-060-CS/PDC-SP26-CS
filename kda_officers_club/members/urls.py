from django.urls import path

from . import card_views, views

app_name = "members"
urlpatterns = [
    path("", views.member_list, name="list"),
    path("new/", views.member_create, name="create"),
    path("<int:pk>/", views.member_detail, name="detail"),
    path("<int:pk>/edit/", views.member_edit, name="edit"),
    path("<int:pk>/print/", views.member_print, name="print"),
    path("<int:pk>/archive/", views.member_archive, name="archive"),
    path("<int:pk>/restore/", views.member_restore, name="restore"),
    path("<int:pk>/photo/", views.member_photo, name="photo"),
    path("<int:pk>/dependents/new/", views.dependent_edit, name="dependent_create"),
    path("<int:pk>/dependents/<int:dep_pk>/", views.dependent_edit, name="dependent_edit"),
    path("<int:pk>/dependents/<int:dep_pk>/delete/", views.dependent_delete, name="dependent_delete"),
    path("<int:pk>/documents/upload/", views.document_upload, name="document_upload"),
    path("<int:pk>/documents/<int:doc_pk>/", views.document_download, name="document_download"),
    path("<int:pk>/documents/<int:doc_pk>/delete/", views.document_delete, name="document_delete"),
    path("<int:pk>/card/issue/", card_views.card_issue, name="card_issue"),
    path("<int:pk>/card/<int:card_pk>/pdf/", card_views.card_pdf, name="card_pdf"),
]
