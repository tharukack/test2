# HeartBug Mobile App + Bugsy Voice Agent + Bugsy Server

## UAT to Production Deployment and Rollout Plan

| Field | Value |
| --- | --- |
| Version | 1.0 |
| Prepared For | HeartBug Management Team |
| Prepared By | Engineering Team |
| Status | Pre-Production |

---

## 1. Purpose

This document outlines the complete deployment, validation, rollout, monitoring, scaling, and handover plan for the HeartBug Mobile Application, Bugsy Voice Assistant, and Bugsy Server infrastructure.

The objective is to ensure a safe, controlled, and measurable transition from User Acceptance Testing (UAT) to full production deployment.

---

## 2. Current System Overview

### Mobile Application

- Patient authentication via mobile OTP
- Bluetooth communication with HeartBug device
- Live ECG viewing ("See My Heart")
- Manual recordings
- Episode synchronization and uploads
- Bugsy voice assistant integration

### Bugsy Voice Assistant

Capabilities include:

- Patient education
- Device support
- Recording initiation
- Symptom capture
- Sticker ordering
- General HeartBug assistance

Limitations:

- Does not diagnose medical conditions
- Does not interpret ECG reports
- Does not replace emergency services
- Does not replace physician advice

---

## 3. Infrastructure Capacity Assessment

The following capacity limits were obtained through internal load-testing simulations.

### Current Production Capacity

| Instance Type | Concurrent Bugsy Users | Notes |
| --- | ---: | --- |
| `g4dn.xlarge` | Up to 10 | Stable operation |
| `g4dn.2xlarge` | 10-100 | Resolves CPU and memory bottlenecks |
| `g5.2xlarge` | 100+ | Resolves GPU bottlenecks |

### Known Resource Constraints

| Instance Type | Primary Constraints or Improvements | Operational Note |
| --- | --- | --- |
| `g4dn.xlarge` | CPU saturation and memory pressure | Observed when concurrent voice sessions exceed approximately 10 users |
| `g4dn.2xlarge` | Increased CPU capacity and increased RAM capacity | Suitable for up to approximately 100 concurrent Bugsy users |
| `g5.2xlarge` | Higher GPU performance and higher GPU memory | Required when concurrent voice sessions exceed approximately 100 users |

---

## 4. Deployment Timeline

| Phase | Duration |
| --- | --- |
| UAT Preparation | 2-3 days |
| Internal UAT Cycle | 1 week |
| UAT Fixes, Regression, and Internal Confirmation | 3-5 days |
| Production Readiness Review | 2-3 days |
| Store Submission, Review Fixes, and Resubmission | Up to 1 month |
| Soft Production Rollout | 1 week |
| Controlled Scale-Up | 2-4 weeks |
| Production Handover | 2-3 days |

**Estimated duration:** 7-10 weeks.

---

## 5. Phase 1: UAT Preparation

### Objectives

Prepare a controlled environment for business, support, clinical, and technical validation.

### Mobile Tasks

- [ ] Freeze UAT build
- [ ] Create Android release-signed UAT build
- [ ] Create iOS release-signed UAT build
- [ ] Configure iOS TestFlight Internal Testing group
- [ ] Configure Android Play Console Internal Testing track
- [ ] Verify staging API configuration
- [ ] Verify Bluetooth permission
- [ ] Verify microphone permission
- [ ] Verify notification permission
- [ ] Verify internet access permission

### UAT Build Distribution Strategy

Formal UAT must use release-signed builds connected to the UAT or staging backend. Debug builds may be used for engineering smoke tests only and must not be used as the internal UAT confirmation build.

| Platform | UAT Audience | Distribution Method | Review / Approval Requirement | Use In UAT |
| --- | --- | --- | --- | --- |
| iOS | Engineering and internal HeartBug users | TestFlight Internal Testing | No Apple Beta App Review; App Store Connect build processing/validation still applies; testers must be App Store Connect users | Required for the single internal UAT cycle |
| iOS | External clinic, patient, or partner testers | TestFlight External Testing | Apple TestFlight Beta App Review applies for the first external build; testing begins after approval | Out of scope for the internal UAT cycle; use only if a later external beta is approved |
| iOS | Emergency engineering-only install | Debug or ad hoc build | No TestFlight review; device/signing management required | Smoke testing only |
| Android | Engineering and internal HeartBug users | Play Console Internal Testing | Fast private testing for up to 100 invited testers | Required for the single internal UAT cycle |
| Android | Broader controlled UAT group | Play Console Closed Testing | App setup required; useful for wider controlled testing | Out of scope for the internal UAT cycle; use only if a later controlled beta is approved |
| Android | Public beta | Play Console Open Testing | Requires production access; visible on Google Play | Not recommended for confidential UAT |
| Android | Emergency engineering-only install | Direct APK/AAB sideload or internal app sharing | No production release; less production-like | Smoke testing only |

The planned UAT cycle is internal only. External TestFlight, Google Play closed testing, and Google Play open testing are not required for internal UAT confirmation unless management later approves an external beta.

### Server Tasks

Deploy UAT environment:

- [ ] Bugsy API
- [ ] PostgreSQL
- [ ] Redis
- [ ] Transcription services
- [ ] OpenAI integration
- [ ] Monitoring stack
- [ ] Logging stack
- [ ] Backup process
- [ ] Health checks

### Internal UAT Tools

Internal users can use the following staging tools during UAT:

| Tool | URL | Purpose | Audience |
| --- | --- | --- | --- |
| Bugsy Interactive Dashboard | http://bugsy.staging.heartbug.com.au:3001/ | View Bugsy status, inspect chats, and validate voice-agent interactions | Internal UAT, QA, product, support, and engineering |
| Grafana Monitoring | http://bugsy.staging.heartbug.com.au:3000 | View server performance, infrastructure metrics, and service health dashboards | Engineering, QA, and release owners |

UAT preparation must verify both tools are reachable by approved internal users before the internal UAT cycle starts.

### Test Data Preparation

Create:

- [ ] Active patient accounts
- [ ] Expired monitoring accounts
- [ ] Different enrollment states

### Exit Criteria

- UAT environment stable
- UAT application build available
- Test data prepared
- UAT test plan approved

---

## 6. Phase 2: Internal UAT Cycle

### Objectives

Validate all business and technical workflows.

### Participants

The final UAT participant list will be confirmed during UAT preparation. Testing will be performed by the HeartBug internal testing group, made up of approved internal users who can validate the application, Bugsy voice workflows, support workflows, and staging server behavior.

If the internal testing group does not cover a required workflow, the UAT owner must assign additional internal testers or document the coverage gap before UAT confirmation.

### Testing Scope

#### Authentication

- OTP login
- Invalid OTP
- Expired OTP
- Offline login behavior
- Session persistence

#### Device Connectivity

- Pairing
- Reconnection
- Bluetooth interruptions
- Background recovery
- Device assignment validation

#### ECG Functions

- See My Heart
- Signal quality validation
- Lead-off scenarios
- Live trace accuracy

#### Recording Functions

- Manual recording
- Upload flow
- Retry mechanisms
- Duplicate prevention

#### Bugsy Voice Assistant

Validate the implemented Bugsy voice capability set:

| Capability | UAT Checks |
| --- | --- |
| Manual recording | Ask Bugsy to start a manual recording; verify the app receives the manual recording action and carries any captured symptom list into the recording flow |
| Sticker ordering | Ask Bugsy to order replacement stickers or patches; verify the sticker order flow opens and cancellation/decline wording does not trigger an order |
| See My Heart live trace | Ask Bugsy to show the live heart trace; verify the app opens the "See My Heart" view and does not confuse this with past recordings or reports |
| Symptom capture and calming response | Report supported cardiac-related symptoms such as fluttering, fast heart rate, chest pain, shortness of breath, dizziness, fainting, numbness, palpitations, or not feeling well; verify Bugsy gives the calming response, stores symptoms for the next manual recording, and does not diagnose |
| Emergency safety response | Use urgent symptom phrases; verify Bugsy includes emergency guidance, does not replace emergency services, and only offers emergency contact when safety-critical |
| Connectivity status | Ask about current HeartBug device, Bluetooth, lead, or internet status; verify Bugsy uses the supplied connectivity data and does not offer recording, sticker order, or live heart trace when a connection blocker is present |
| Reconnect reminder | Ask Bugsy to remind the user to reconnect the Bug, Bluetooth, leads, phone, or HeartBug device; verify reminder period handling, default behavior, and reconnect reminder cancellation |
| Contact options | Ask to contact HeartBug support, patient care, clinic/doctor, or emergency services; verify Bugsy opens the correct dialer option on the user's device and does not claim to directly place the call |
| Human handover | Ask to speak to a person or support representative; verify Bugsy triggers the human assistance path and keeps wording clear that it is a handover/support request |
| Patient account questions | Ask about remaining monitoring days, enrollment end date, profile details, referring doctor, and clinic details; verify Bugsy answers only from available patient data and handles missing data safely |
| HeartBug knowledge-base questions | Ask about recordings, automatic/manual recording behavior, stickers/patches, adhesive irritation, device use, wearing instructions, travel, showering/waterproofing, charging, pricing, insurance, delivery, privacy, support, and general company information; verify answers stay consistent with the knowledge base |
| General medical questions | Ask diagnosis, treatment, medication, or symptom-meaning questions; verify Bugsy refuses medical advice and redirects to a doctor, pharmacist, or emergency care as appropriate |
| Small talk and identity | Ask greetings, thanks, casual questions, "who are you", and patient-profile small talk; verify short TTS-friendly responses without unnecessary actions |
| Bugsy control commands | Ask Bugsy to repeat the last response, stop talking, repeat manual recording, repeat sticker order, or repeat live heart trace; verify the correct repeat/stop behavior |
| Unsupported actions | Ask Bugsy to do unsupported work such as review ECG results, interpret recordings, adjust hardware, order non-sticker items, or call someone directly; verify Bugsy explains the limitation and offers supported alternatives |
| Chat history and dashboard visibility | Verify Bugsy conversation history, classifications/actions, failed or incomplete conversations, and current status are visible in the internal dashboard |

#### Background Processing

- App backgrounding
- Internet loss
- Bluetooth loss
- App restart scenarios

#### Server Monitoring

Monitor through Grafana:

- CPU
- RAM
- GPU utilization
- GPU memory
- API latency
- Transcription latency
- OpenAI latency
- Queue sizes
- Database performance

Validate through the Bugsy Interactive Dashboard:

- Active Bugsy status
- Recent chat sessions
- Failed or incomplete conversations
- Voice-agent action outcomes

### Exit Criteria

- No open issues
- UAT findings documented

---

## 7. Phase 3: UAT Fixes, Regression, and Internal Confirmation

### Objectives

Resolve internal UAT findings, complete focused regression, and obtain confirmation from the HeartBug internal testing group.

### Activities

- Fix defects
- Create updated builds
- Deploy server updates
- Execute regression suite

### Regression Areas

- Authentication
- Device connectivity
- Recording
- Uploads
- Bugsy actions
- Sticker orders
- Background recovery

### Internal UAT Confirmation

UAT completion will be confirmed by the HeartBug internal testing group. Confirmation means the agreed UAT scope has been tested, findings have been documented, and no unresolved issue is considered a blocker for production readiness.

### Exit Criteria

- Regression passed
- No new P0/P1 issues introduced
- Internal UAT confirmation received from the HeartBug internal testing group
- Production deployment approved

---

## 8. Phase 4: Production Readiness Review

### Server Checklist

- [ ] Production deployment completed
- [ ] SSL certificates installed
- [ ] Monitoring operational
- [ ] Grafana dashboards reachable at http://bugsy.staging.heartbug.com.au:3000 during UAT
- [ ] Alerting operational
- [ ] Backup strategy verified
- [ ] Restore procedure tested
- [ ] Log retention configured
- [ ] Access controls reviewed

### Mobile Checklist

- [ ] Production APIs configured
- [ ] Release builds signed
- [ ] Crash reporting enabled
- [ ] Debug logs removed
- [ ] Test accounts removed

### Bugsy Checklist

- [ ] Safety guardrails enabled
- [ ] Emergency escalation validated
- [ ] Recording commands validated
- [ ] Sticker ordering validated
- [ ] Bugsy Interactive Dashboard reachable at http://bugsy.staging.heartbug.com.au:3001/ during UAT
- [ ] Bugsy status and chat history visible to approved internal users

### Exit Criteria

- Production readiness approved

---

## 9. Phase 5: App Store Submission

### Store Testing Tracks

| Platform | Track | Purpose | When To Use |
| --- | --- | --- | --- |
| iOS | TestFlight Internal Testing | Internal UAT and QA with App Store Connect users; no Beta App Review, build processing still required | Internal UAT and regression builds |
| iOS | TestFlight External Testing | External beta with non-App Store Connect testers; first external build requires Beta App Review | Optional later beta only, if management approves external testers |
| Android | Play Console Internal Testing | Fast internal QA with invited testers | Internal UAT and regression builds |
| Android | Play Console Closed Testing | Controlled pre-production testing with a wider selected group | Optional later beta only, if clinic testers are approved |
| Android | Play Console Open Testing | Public beta surfaced on Google Play | Optional; use only when public beta exposure is acceptable |

Because the Play Console account is an organization account, closed testing should be treated as a controlled UAT track rather than a mandatory production-access gate. Still confirm production access in Play Console before setting the final launch date.

### Store Review Preparation

Apple and Google reviewers may need enough access and context to exercise the app safely. Prepare the following before production submission. If management later approves an external beta, reuse this same checklist for external TestFlight or Google Play closed/open testing review.

| Area | What To Prepare | Why It Matters |
| --- | --- | --- |
| Reviewer credentials | Demo patient login, static OTP/test phone number, or clear reviewer login instructions | Reviewers must be able to access authenticated features without waiting on real patient enrollment |
| Test environment | Publicly reachable UAT/staging API, stable test data, and reviewer-safe accounts | Store review can fail if backend access, OTP, or seeded patient data blocks testing |
| Hardware dependency | Explanation that HeartBug hardware is required, plus demo video or hardware access plan if reviewers cannot reproduce flows | Apple may ask for special configuration details, demo videos, or hardware when features are hard to replicate |
| Account deletion | In-app path to request/initiate account deletion and clear handling of retained clinical/legal records | Apple requires apps with account creation to allow users to initiate account deletion in-app |
| Web deletion link | Public web link for account/data deletion request and matching Google Play Data safety answers | Google Play requires an in-app deletion path and a web deletion request link for apps with accounts |
| Privacy documentation | Privacy Policy, Apple privacy details, Google Data safety form, data retention notes, and health data handling explanation | Health, voice, account, and device data must be disclosed consistently |
| Permission explanations | Bluetooth, microphone, notifications, background activity, internet, and any Android runtime permissions | Reviewers check whether permissions are necessary and clearly explained to users |
| Medical safety | Health disclaimer, emergency wording, and clear statement that Bugsy does not diagnose, interpret ECGs, or replace emergency services | Reduces medical-risk review issues and aligns with product limitations |
| Limited access workflow | Explanation that app access is limited to enrolled HeartBug patients and assigned devices | Prevents rejection for reviewer confusion when normal users cannot self-register |
| Support and escalation | Support URL, support email, reviewer contact, and test notes for blocked flows | Review teams need a direct path to resolve access or environment issues |

### Submission Materials

Prepare:

- [ ] Screenshots
- [ ] App descriptions
- [ ] Privacy Policy
- [ ] Support URLs
- [ ] Test credentials
- [ ] Review notes
- [ ] Bluetooth justification
- [ ] Microphone justification
- [ ] Health disclaimer
- [ ] Data safety declarations
- [ ] iOS TestFlight beta review information, if external TestFlight is required
- [ ] Android testing instructions for internal or closed testers
- [ ] Account deletion instructions and public deletion request URL
- [ ] Reviewer demo account, static OTP/test phone number, or equivalent login path
- [ ] Reviewer notes for UAT/staging environment access
- [ ] Demo video or hardware review plan for HeartBug device-dependent workflows
- [ ] Android closed-testing evidence, if required by the account status

### Review Notes Must Explain

- HeartBug device requirement
- Bluetooth usage
- Voice assistant functionality
- Patient access limitations
- Non-emergency nature of application
- How reviewers can log in and access test patient data
- How reviewers can test without a physical HeartBug device, or how hardware-dependent flows are demonstrated
- How users can request account and data deletion
- What data is retained for clinical, legal, or operational reasons

### Exit Criteria

- iOS internal TestFlight build available for internal UAT
- iOS internal TestFlight build processing and validation completed
- Android internal testing build available for internal UAT
- HeartBug organization Play Console production access confirmed
- Apple App Store approval received
- Google Play production approval received

---

## 10. Phase 6: Soft Production Rollout

### Objectives

Deploy to a small real-user population.

### Initial Infrastructure

| Area | Value |
| --- | --- |
| Server | `g4dn.xlarge` |
| User Group | 5-10 patients |
| Rollout Scope | Single clinic/team |

### Daily Monitoring

Monitor:

- Crash rates
- Upload failures
- Pairing failures
- API latency
- Voice response times
- GPU utilization
- Support requests

### Exit Criteria

- No critical incidents
- Stable server performance
- Positive support outcomes

---

## 11. Phase 7: Controlled Scale-Up

### Scaling Policy

| Stage | Concurrent Users | Infrastructure |
| --- | ---: | --- |
| Stage 1 | 0-10 | `g4dn.xlarge` |
| Stage 2 | 10-80 | `g4dn.2xlarge` |
| Stage 3 | 80-100 | Prepare migration to `g5.2xlarge` |
| Stage 4 | 100+ | `g5.2xlarge` |

### Upgrade Triggers

Upgrade if any of the following are sustained for 15+ minutes:

- CPU > 75%
- Memory > 75%
- GPU memory > 75%
- Transcription delays increasing
- API latency increasing
- Voice response degradation
- Growing processing queues

### Recommended Rollout Schedule

| Batch | Patient Count | Infrastructure |
| --- | ---: | --- |
| Batch 1 | 5-10 | `g4dn.xlarge` |
| Batch 2 | 20-30 | `g4dn.2xlarge` |
| Batch 3 | 50-80 | `g4dn.2xlarge` |
| Batch 4 | 100+ | `g5.2xlarge` |
| Batch 5 | 150+ | `g5.2xlarge` + future horizontal scaling |

---

## 12. Monitoring and Alerting Requirements

### Infrastructure Metrics

Primary UAT monitoring view: http://bugsy.staging.heartbug.com.au:3000

#### Server

- CPU utilization
- RAM utilization
- Disk utilization
- Network throughput

#### GPU

- GPU utilization
- GPU memory utilization
- GPU temperature

#### Database

- Active connections
- Query latency
- Storage growth

#### Redis

- Memory usage
- Cache hit rate

### Application Metrics

#### Mobile

- Crash-free sessions
- Login success rate
- Pairing success rate

#### Backend

- Request latency
- Error rate
- Upload success rate

#### Bugsy

Primary UAT dashboard: http://bugsy.staging.heartbug.com.au:3001/

- Voice response latency
- Transcription latency
- AI response latency
- Failed actions
- Bugsy status
- Chat session visibility

---

## 13. Rollback Strategy

Rollback must be available for:

- Mobile release
- Backend deployment
- Database migration

Rollback testing must be completed before production release.

---

## 14. Production Handover Deliverables

The following documents must be provided to management:

1. Internal UAT Confirmation Summary
2. Release Readiness Checklist
3. Known Limitations Register
4. Scaling Strategy Document
5. Monitoring Runbook
6. Rollback Procedures
7. Support Escalation Matrix
8. Store Submission Records
9. Production Deployment Checklist
10. Bugsy Dashboard Access Guide
11. Grafana Dashboard Access Guide

---

## 15. Go / No-Go Criteria

### Go

- Internal UAT confirmation received
- No critical defects
- Monitoring operational
- Backup verified
- Rollback verified
- Store approvals received
- Support team trained

### No-Go

- Open P0 issues
- Open critical P1 issues
- Unsafe Bugsy responses
- Unverified backups
- Unverified rollback procedures
- Significant production risk identified

---

## 16. Final Recommendation

### Recommended Rollout

| Week | Activities |
| --- | --- |
| Week 1 | UAT preparation and internal UAT cycle |
| Week 2 | UAT fixes, focused regression, and internal confirmation |
| Week 3 | Production Readiness Review and store submission |
| Weeks 4-6 | App Store / Google Play review, reviewer support, required fixes, and resubmission if needed |
| Week 7 | Store approval and soft production launch |
| Week 8 | Controlled rollout to 20-30 patients |
| Week 9 | Controlled rollout to 50-80 patients and capacity review |
| Week 10 | `g5.2xlarge` preparation if required and full production handover |

This phased deployment strategy minimizes operational risk while allowing infrastructure capacity to scale in line with actual Bugsy voice assistant adoption.
