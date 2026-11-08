# Local browser review

2026-11-07. Synthetic local identities, organizations, agreements and financial entries only. The preview uses test
configuration with MFA disabled; production MFA behavior is tested separately. These pictures do not show deployed
servers, real patients, a signed customer agreement, actual cash or a delivered external notification.

Chrome, Arabic RTL, desktop 1440 x 1000 and mobile 390 x 844. The five screens below had no document-level horizontal
overflow and no uncaught JavaScript errors. Switching the Control UI to English produced LTR layout.

- [Control overview](control_overview_ar.png)
- [Control money on mobile](control_finance_ar_mobile.png)
- [Recovery team and workspace](recovery_team_ar.png)
- [Recovery privacy](recovery_privacy_ar.png)
- [Recovery privacy on mobile](recovery_privacy_ar_mobile.png)

A synthetic patient request was registered and its identity verified through the UI. Its creator's attempt to approve
it was refused with an Arabic explanation, preserving independent approval. A synthetic SAR 23.45 payment followed
by a SAR 23.45 refund returned collected cash to its starting balance. No external notification was sent.
