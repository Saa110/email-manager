from django import forms

from inbox.models import Account, Filter
from inbox.services.imap_sync import guess_imap_host


class AccountForm(forms.ModelForm):
    password = forms.CharField(
        widget=forms.PasswordInput(render_value=False),
        help_text="An app password (Gmail, Outlook, Yahoo and iCloud need one). "
        "Stored in your system's password store (macOS Keychain or Windows Credential Manager), not in MailHub's database.",
    )
    imap_host = forms.CharField(required=False, help_text="Leave blank to auto-detect")
    username = forms.CharField(required=False, help_text="Leave blank to use the email address")

    class Meta:
        model = Account
        fields = ["name", "email", "imap_host", "imap_port", "username", "color"]
        widgets = {"color": forms.TextInput(attrs={"type": "color"})}

    def clean(self):
        data = super().clean()
        email = data.get("email", "")
        if email:
            data["imap_host"] = data.get("imap_host") or guess_imap_host(email)
            data["username"] = data.get("username") or email
        return data


class FilterForm(forms.ModelForm):
    class Meta:
        model = Filter
        fields = ["name", "description", "color"]
        widgets = {
            "description": forms.Textarea(
                attrs={
                    "rows": 3,
                    "placeholder": "e.g. Replies from companies or recruiters about my job "
                    "applications, interviews or offers. Not job-board newsletters.",
                }
            ),
            "color": forms.TextInput(attrs={"type": "color"}),
        }
