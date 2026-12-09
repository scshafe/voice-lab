// Sign-in and status (design §6.1; checklist S-01 to S-05, A-02): the account, the
// settings, the server and its gates, the job runner, the upload approval (D-021: Approve
// uploads to my PC, the app's `approval`), the spool, the evidence report.
import QtQuick
import QtQuick.Layouts
import Scshafe.Ui
import VoiceLab.Controls

ScreenPage {
    id: page
    objectName: "statusScreen"
    title: "Status"
    tagline: "Sign-in, the voice-lab server, and the sessions waiting on this machine."

    SuiBanner {
        objectName: "setupBanner"
        Layout.fillWidth: true
        visible: !app.configured
        tone: "warn"
        title: "Set up the server"
        InfoTip {
            objectName: "setupInfo"
            title: "Set up the server"
            text: "Set the voice-lab server and the Pocket ID issuer before signing in."
        }
        SuiButton { text: "Settings…"; variant: "secondary"; onClicked: app.openSettings() }
    }

    Card {
        heading: "Account"
        RowLayout {
            spacing: SuiTheme.spaceSm
            SuiText {
                objectName: "accountText"
                Layout.fillWidth: true
                text: app.signedIn ? "Signed in as " + app.account
                    : app.authBusy ? "Waiting for the browser…" : "Not signed in."
            }
            SuiButton {
                objectName: "signInButton"
                text: app.signedIn ? "Sign out" : "Sign in"
                variant: app.signedIn ? "ghost" : "primary"
                enabled: !app.authBusy && (app.signedIn || app.configured)
                onClicked: app.signedIn ? app.signOut() : app.signIn()
            }
            SuiButton {
                objectName: "cancelSignInButton"
                visible: app.authBusy
                text: "Cancel"
                variant: "ghost"
                onClicked: app.cancelSignIn()
            }
            SuiButton {
                objectName: "settingsButton"
                text: "Settings…"
                variant: "ghost"
                onClicked: app.openSettings()
            }
            InfoTip {
                objectName: "settingsSourceInfo"
                title: "Settings"
                text: "Settings from " + app.settingsSource + "."
            }
        }
    }

    Card {
        heading: "Server"
        GridLayout {
            columns: 2
            columnSpacing: SuiTheme.spaceLg
            rowSpacing: SuiTheme.spaceXs
            SuiText { text: "Address"; variant: "label" }
            SuiText { objectName: "serverAddress"; text: app.server || "not set"; variant: "code" }
            SuiText { text: "Build"; variant: "label" }
            SuiText { objectName: "serverBuild"; text: status.serverBuild || "—"; variant: "code" }
            SuiText { text: "API versions"; variant: "label" }
            SuiText { objectName: "apiVersions"; text: status.apiVersions || "—" }
            SuiText { text: "Minimum client"; variant: "label" }
            SuiText { objectName: "minimumClient"; text: status.minimumClientVersion || "—" }
            SuiText { text: "This app"; variant: "label" }
            SuiText { objectName: "appVersion"; text: app.version }
        }
        SuiBanner {
            objectName: "clientProblem"
            Layout.fillWidth: true
            visible: status.clientProblem !== ""
            tone: "danger"
            title: "Update the app"
            text: status.clientProblem
        }
        SuiText {
            objectName: "statusError"
            Layout.fillWidth: true
            visible: status.error !== ""
            text: status.error
            tone: "danger"
            wrapMode: Text.Wrap
        }
        RowLayout {
            SuiText {
                text: status.state === "loading" ? "Asking the server…" : ""
                variant: "caption"
                Layout.fillWidth: true
            }
            SuiButton {
                objectName: "refreshStatus"
                text: "Refresh"
                variant: "secondary"
                enabled: app.signedIn && status.state !== "loading"
                onClicked: status.refresh()
            }
        }
    }

    Card {
        objectName: "statusUploadsCard"
        heading: "Uploads to the PC"
        info: "Recordings go only to the PC you approve, for a year at most (D-021). The app looks the PC up in Tailscale; pressing Approve in its dialog is your review."
        RowLayout {
            spacing: SuiTheme.spaceSm
            SuiText {
                objectName: "approvalSummary"
                Layout.fillWidth: true
                text: approval.summary
                tone: approval.needed ? "warn" : ""
                wrapMode: Text.Wrap
            }
            SuiButton {
                objectName: "statusApprove"
                text: "Approve uploads to my PC"
                variant: approval.needed || approval.expiringSoon ? "primary" : "secondary"
                enabled: !approval.busy && app.server !== ""
                onClicked: approval.begin()
            }
        }
    }

    Card {
        objectName: "statusGatesCard"
        heading: "The server's gates"
        info: "What the operator enabled on the server. Playback needs a recorded approval there; transcript text and feature detail need their local stores."
        RowLayout {
            spacing: SuiTheme.spaceSm
            SuiChip {
                objectName: "gatePlayback"
                text: "Playback: " + (status.playbackEnabled ? "on" : "off")
                tone: status.playbackEnabled ? "ok" : "neutral"
                dot: true
            }
            SuiChip {
                objectName: "gateTranscript"
                text: "Transcript text: " + (status.transcriptTextEnabled ? "on" : "off")
                tone: status.transcriptTextEnabled ? "ok" : "neutral"
                dot: true
            }
            SuiChip {
                objectName: "gateFeatures"
                text: "Feature detail: " + (status.featureDetailEnabled ? "on" : "off")
                tone: status.featureDetailEnabled ? "ok" : "neutral"
                dot: true
            }
        }
    }

    Card {
        objectName: "statusJobsCard"
        heading: "Job runner"
        info: "The PC's journey pipeline (GET /api/v1/watch)."
        Repeater {
            model: status.watchLines
            delegate: SuiText {
                required property var modelData
                objectName: "watchLine"
                text: modelData
            }
        }
        SuiText { visible: status.watchLines.length === 0; text: "—"; variant: "caption" }
    }

    Card {
        objectName: "statusHostCard"
        heading: "The PC's units"
        info: "How old each vault copy of the PC's library is, and the PC's units whose last run failed (GET /api/v1/status). The laptop's copy is stale after 36 hours, the Air's after 14 days."
        SuiBanner {
            objectName: "hostWarning"
            Layout.fillWidth: true
            visible: status.hostWarning !== ""
            tone: "warn"
            title: "Needs a look"
            text: status.hostWarning
        }
        Repeater {
            model: status.hostLines
            delegate: SuiText {
                required property var modelData
                objectName: "hostLine"
                Layout.fillWidth: true
                text: modelData
                wrapMode: Text.Wrap
            }
        }
        SuiText { visible: status.hostLines.length === 0; text: "—"; variant: "caption" }
    }

    Card {
        objectName: "statusSpoolCard"
        heading: "Spool"
        info: "Measurement sessions stay on this machine until the server accepts them."
        RowLayout {
            SuiText { objectName: "spoolText"; Layout.fillWidth: true; text: status.spoolText; wrapMode: Text.Wrap }
            SuiButton { text: "Open Uploads"; variant: "secondary"; onClicked: app.navigate("uploads") }
        }
    }

    Card {
        objectName: "statusReportCard"
        heading: "Evidence report"
        info: "The web view renders the evidence report; it opens in your browser, behind the same sign-in."
        SuiButton {
            objectName: "openReport"
            text: "Open the evidence report"
            enabled: app.configured
            onClicked: app.openReport()
        }
    }
}
