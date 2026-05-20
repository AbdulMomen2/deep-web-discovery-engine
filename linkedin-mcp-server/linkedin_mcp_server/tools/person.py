"""
LinkedIn person profile scraping tools.

Uses innerText extraction for resilient profile data capture
with configurable section selection.
"""

import logging
from typing import Annotated, Any

from fastmcp import Context, FastMCP
from pydantic import Field

from linkedin_mcp_server.callbacks import MCPContextProgressCallback
from linkedin_mcp_server.constants import (
    TOOL_TIMEOUT_SECONDS,
    TOOL_TIMEOUT_SECONDS_FAST,
    TOOL_TIMEOUT_SECONDS_SLOW,
)
from linkedin_mcp_server.core.exceptions import AuthenticationError
from linkedin_mcp_server.dependencies import get_ready_extractor, handle_auth_error
from linkedin_mcp_server.error_handler import raise_tool_error
from linkedin_mcp_server.scraping import parse_person_sections

logger = logging.getLogger(__name__)


def register_person_tools(mcp: FastMCP) -> None:
    """Register all person-related tools with the MCP server."""

    @mcp.tool(
        timeout=TOOL_TIMEOUT_SECONDS,
        title="Get Person Profile",
        annotations={"readOnlyHint": True, "openWorldHint": True},
        tags={"person", "scraping"},
        exclude_args=["extractor"],
    )
    async def get_person_profile(
        linkedin_username: str,
        ctx: Context,
        sections: str | None = None,
        max_scrolls: Annotated[int, Field(ge=1, le=50)] | None = None,
        extractor: Any | None = None,
    ) -> dict[str, Any]:
        """
        Get a specific person's LinkedIn profile.

        Args:
            linkedin_username: LinkedIn username (e.g., "stickerdaniel", "williamhgates")
            ctx: FastMCP context for progress reporting
            sections: Comma-separated list of extra sections to scrape.
                The main profile page is always included.
                Available sections: experience, education, interests, honors, languages, certifications, skills, projects, contact_info, posts
                Examples: "experience,education", "contact_info", "skills,projects", "honors,languages", "posts"
                Default (None) scrapes only the main profile page.
            max_scrolls: Maximum pagination attempts per section to load more content.
                On detail sections (experience, certifications, skills, etc.) this
                is the max number of "Show more" button clicks. On activity/posts
                it is the max scroll-to-bottom iterations. Applies to all sections
                in this call. Default (None) uses 5 for detail sections and 10 for
                posts. Increase when a profile has many items in a section
                (e.g., 30+ certifications, max_scrolls=20). To avoid slowing down
                other sections, request heavy sections in a separate call.

        Returns:
            Dict with url, sections (name -> raw text), and optional references.
            Sections may be absent if extraction yielded no content for that page.
            Includes unknown_sections list when unrecognised names are passed.
            The LLM should parse the raw text in each section.
        """
        try:
            extractor = extractor or await get_ready_extractor(
                ctx, tool_name="get_person_profile"
            )
            requested, unknown = parse_person_sections(sections)

            logger.info(
                "Scraping profile: %s (sections=%s)",
                linkedin_username,
                sections,
            )

            cb = MCPContextProgressCallback(ctx)
            result = await extractor.scrape_person(
                linkedin_username,
                requested,
                callbacks=cb,
                max_scrolls=max_scrolls,
            )

            if unknown:
                result["unknown_sections"] = unknown

            return result

        except AuthenticationError as e:
            try:
                await handle_auth_error(e, ctx)
            except Exception as relogin_exc:
                raise_tool_error(relogin_exc, "get_person_profile")
        except Exception as e:
            raise_tool_error(e, "get_person_profile")  # NoReturn

    @mcp.tool(
        timeout=TOOL_TIMEOUT_SECONDS_SLOW,
        title="Search People",
        annotations={"readOnlyHint": True, "openWorldHint": True},
        tags={"person", "search"},
        exclude_args=["extractor"],
    )
    async def search_people(
        keywords: str,
        ctx: Context,
        location: str | None = None,
        max_pages: Annotated[int, Field(ge=1, le=10)] = 3,
        sub_locations: list[str] | None = None,
        extractor: Any | None = None,
    ) -> dict[str, Any]:
        """
        Search for people on LinkedIn.

        Paginates through results — LinkedIn shows ~10 profiles per page.
        Use max_pages to control how many pages to load (default 3 = ~30 results).
        LinkedIn caps total results at ~100 per unique query regardless of pages.

        To exceed the ~100-result cap, pass sub_locations: the tool runs one
        search per sub-location and merges the results.  For example, to cover
        all of California pass location="California" and
        sub_locations=["San Francisco", "Los Angeles", "San Diego"].

        Args:
            keywords:      Search keywords (e.g., "software engineer", "recruiter at Google")
            ctx:           FastMCP context for progress reporting
            location:      Optional location filter (e.g., "New York", "Remote")
            max_pages:     Maximum result pages to load per query (1-10, default 3)
            sub_locations: Optional list of more-specific locations to query
                           separately and merge.  Each sub-location is searched
                           with the same keywords and max_pages.  Useful for
                           bypassing LinkedIn's ~100-result cap per query.
                           Example: ["New York City", "Brooklyn", "Queens"]

        Returns:
            Dict with url, sections (name -> raw text), and optional references.
            The LLM should parse the raw text to extract individual people and their profiles.
        """
        try:
            extractor = extractor or await get_ready_extractor(
                ctx, tool_name="search_people"
            )

            # Build the list of (location, label) pairs to query
            queries: list[tuple[str | None, str]] = []
            if sub_locations:
                for sub_loc in sub_locations:
                    queries.append((sub_loc, sub_loc))
            else:
                queries.append((location, location or "all"))

            logger.info(
                "Searching people: keywords='%s', location='%s', max_pages=%d, sub_locations=%s",
                keywords,
                location,
                max_pages,
                sub_locations,
            )

            await ctx.report_progress(
                progress=0, total=100, message="Starting people search"
            )

            if len(queries) == 1:
                # Fast path: single query, no merging needed
                result = await extractor.search_people(
                    keywords, queries[0][0], max_pages=max_pages
                )
            else:
                # Multi-location path: run each sub-location query and merge
                all_sections: dict[str, list[str]] = {}
                all_references: list[Any] = []
                base_url = result_url = ""

                for i, (loc, label) in enumerate(queries):
                    await ctx.report_progress(
                        progress=int(i / len(queries) * 90),
                        total=100,
                        message=f"Searching location: {label}",
                    )
                    sub_result = await extractor.search_people(
                        keywords, loc, max_pages=max_pages
                    )
                    if not base_url:
                        base_url = sub_result.get("url", "")
                        result_url = base_url
                    for sec_name, sec_text in sub_result.get("sections", {}).items():
                        all_sections.setdefault(sec_name, []).append(sec_text)
                    for refs in sub_result.get("references", {}).values():
                        all_references.extend(refs)

                merged_sections = {
                    k: "\n---\n".join(v) for k, v in all_sections.items()
                }
                result = {"url": result_url, "sections": merged_sections}
                if all_references:
                    from linkedin_mcp_server.scraping.link_metadata import dedupe_references
                    result["references"] = {
                        "search_results": dedupe_references(all_references, cap=200)
                    }

            await ctx.report_progress(progress=100, total=100, message="Complete")

            return result

        except AuthenticationError as e:
            try:
                await handle_auth_error(e, ctx)
            except Exception as relogin_exc:
                raise_tool_error(relogin_exc, "search_people")
        except Exception as e:
            raise_tool_error(e, "search_people")  # NoReturn

    @mcp.tool(
        timeout=TOOL_TIMEOUT_SECONDS,
        title="Connect With Person",
        annotations={"destructiveHint": True, "openWorldHint": True},
        tags={"person", "actions"},
        exclude_args=["extractor"],
    )
    async def connect_with_person(
        linkedin_username: str,
        ctx: Context,
        note: str | None = None,
        extractor: Any | None = None,
    ) -> dict[str, Any]:
        """
        Send a LinkedIn connection request or accept an incoming one.

        ⚠️  KNOWN ISSUE: This tool is currently unreliable.
        See: https://github.com/stickerdaniel/linkedin-mcp-server/issues/365

        The connection flow relies on detecting button text from scraped innerText,
        which breaks when LinkedIn changes its UI. The tool may return incorrect
        status values or fail silently. Do not use this in automated pipelines
        until the issue is resolved.

        The tool is annotated with destructiveHint so MCP clients will
        prompt for user confirmation before execution.

        Args:
            linkedin_username: LinkedIn username (e.g., "stickerdaniel", "williamhgates")
            ctx: FastMCP context for progress reporting
            note: Optional note to include with the invitation

        Returns:
            Dict with url, status, message, and note_sent.
            Statuses: pending, already_connected, follow_only,
            connect_unavailable, unavailable, send_failed,
            note_not_supported, connected, or accepted.
        """
        # Surface the known issue as a warning in the response so callers
        # are not silently misled by incorrect status values.
        logger.warning(
            "connect_with_person is known to be unreliable "
            "(https://github.com/stickerdaniel/linkedin-mcp-server/issues/365). "
            "Results may be incorrect."
        )
        await ctx.report_progress(
            progress=0,
            total=100,
            message="⚠️ connect_with_person has a known issue (#365) — results may be unreliable",
        )

        try:
            extractor = extractor or await get_ready_extractor(
                ctx, tool_name="connect_with_person"
            )
            logger.info(
                "Connecting with person: %s (note=%s)",
                linkedin_username,
                note is not None,
            )

            result = await extractor.connect_with_person(
                linkedin_username,
                note=note,
            )

            # Attach the known-issue warning to the result so callers see it
            result["known_issue"] = (
                "This tool is unreliable — see "
                "https://github.com/stickerdaniel/linkedin-mcp-server/issues/365"
            )

            await ctx.report_progress(progress=100, total=100, message="Complete")

            return result

        except AuthenticationError as e:
            try:
                await handle_auth_error(e, ctx)
            except Exception as relogin_exc:
                raise_tool_error(relogin_exc, "connect_with_person")
        except Exception as e:
            raise_tool_error(e, "connect_with_person")  # NoReturn

    @mcp.tool(
        timeout=TOOL_TIMEOUT_SECONDS,
        title="Get Sidebar Profiles",
        annotations={"readOnlyHint": True, "openWorldHint": True},
        tags={"person", "scraping"},
        exclude_args=["extractor"],
    )
    async def get_sidebar_profiles(
        linkedin_username: str,
        ctx: Context,
        extractor: Any | None = None,
    ) -> dict[str, Any]:
        """
        Get profile links from sidebar recommendation sections on a LinkedIn profile page.

        Extracts profiles from "More profiles for you", "Explore premium profiles",
        and "People you may know" sidebar sections. Follows "Show all" links to
        return the full list from each section. Sections that redirect to
        linkedin.com/premium are skipped.

        Args:
            linkedin_username: LinkedIn username of the profile page to scrape
                (e.g., "stickerdaniel", "williamhgates")
            ctx: FastMCP context for progress reporting

        Returns:
            Dict with url and sidebar_profiles mapping section key to a list of
            /in/username/ paths. Only sections present on the page are included.
        """
        try:
            extractor = extractor or await get_ready_extractor(
                ctx, tool_name="get_sidebar_profiles"
            )
            logger.info("Getting sidebar profiles for: %s", linkedin_username)

            await ctx.report_progress(
                progress=0, total=100, message="Extracting sidebar profiles"
            )

            result = await extractor.get_sidebar_profiles(linkedin_username)

            await ctx.report_progress(progress=100, total=100, message="Complete")

            return result

        except AuthenticationError as e:
            try:
                await handle_auth_error(e, ctx)
            except Exception as relogin_exc:
                raise_tool_error(relogin_exc, "get_sidebar_profiles")
        except Exception as e:
            raise_tool_error(e, "get_sidebar_profiles")  # NoReturn
