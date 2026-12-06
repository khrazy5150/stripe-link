"""The platform's sender settings (app_config.email): the keys, and what each falls back to.

Pure -- no I/O. `platform_config.email_config` reads the stored section over these; `documents.validate_app_config`
refuses a key not named here. Kept apart from platform_config because that module reads APP_CONFIG_TABLE, and
the validator is imported by nearly every function.
"""

# The platform's sender addresses, by PURPOSE (app_config.email). One address used to serve every purpose --
# the sender of every receipt, the support form's inbox and the legal contact were all support@juniorbay.net --
# so retiring it meant a deploy. Now the address is a config edit, and these are only what a section that is
# missing, partial or unreadable falls back to. They are the CURRENT addresses on purpose: a fallback naming
# the retired domain would quietly bring it back the first time a read failed.
EMAIL_DEFAULTS: dict[str, str] = {
    "transactional_from": "notifications@juniorbay.com",  # mail a tenant sends its customers
    "support_from": "support@juniorbay.com",              # mail Junior Bay itself writes (verification codes)
    "support_inbox": "support@juniorbay.com",             # where the public support form delivers
    "alerts_from": "alerts@juniorbay.com",                # operational alerts (the Attention service)
    "default_reply_to": "support@juniorbay.com",          # replies, when the sender named nobody to reply to
    "default_display_name": "Junior Bay",                 # the name, when the sender gave none
}
