"""Student profiles, friendships, blocking, and reports (/api/social).

- relationships: usernames, friendship and block lookups, person summaries
- avatars: profile picture URLs and image processing
- course_codes: loose course-code matching
- profile, people, friends, blocks, reports: the endpoints

Import helpers from the module that defines them.
"""

from fastapi import APIRouter

from app.social import blocks, friends, people, profile, reports

router = APIRouter()
for module in (profile, people, friends, blocks, reports):
    router.include_router(module.router, prefix="/api/social", tags=["social"])
