from enum import Enum
from typing import List, Literal, Optional, Union
from pydantic import BaseModel, ConfigDict, Field


class ComputerAction(str, Enum):
    """Computer action types."""

    CLICK = "click"
    DRAG = "drag"
    HOLD_KEY = "hold_key"
    MOUSE_DOWN = "mouse_down"
    MOUSE_UP = "mouse_up"
    MOVE_MOUSE = "move_mouse"
    PRESS_KEYS = "press_keys"
    SCREENSHOT = "screenshot"
    CURSOR_POSITION = "cursor_position"
    SCROLL = "scroll"
    TYPE_TEXT = "type_text"
    GET_CLIPBOARD_TEXT = "get_clipboard_text"
    PUT_SELECTION_TEXT = "put_selection_text"
    LIST_WINDOWS = "list_windows"


ComputerActionMouseButton = Literal[
    "left", "right", "middle", "back", "forward", "wheel"
]


class Coordinate(BaseModel):
    """Coordinate model for drag actions."""

    x: int
    y: int


class ClickActionParams(BaseModel):
    """Parameters for click action."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.CLICK] = ComputerAction.CLICK
    x: Optional[int] = Field(default=None)
    y: Optional[int] = Field(default=None)
    button: ComputerActionMouseButton = Field(default="left")
    num_clicks: int = Field(serialization_alias="numClicks", default=1)
    keys: Optional[List[str]] = None
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )
    smooth: Optional[bool] = None
    """Move the pointer along a curved path instead of jumping."""
    duration_ms: Optional[int] = Field(serialization_alias="durationMs", default=None)
    """How long the smooth movement takes, 50 to 5000 ms. By default it
    depends on the distance. Ignored without smooth."""


class DragActionParams(BaseModel):
    """Parameters for drag action."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.DRAG] = ComputerAction.DRAG
    path: List[Coordinate]
    keys: Optional[List[str]] = None
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )
    smooth: Optional[bool] = None
    """Move the pointer along a curved path instead of jumping."""
    duration_ms: Optional[int] = Field(serialization_alias="durationMs", default=None)
    """How long the whole smooth drag takes, 50 to 10000 ms. By default it
    depends on the distance. Ignored without smooth."""


class PressKeysActionParams(BaseModel):
    """Parameters for press keys action."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.PRESS_KEYS] = ComputerAction.PRESS_KEYS
    keys: List[str]
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )


class HoldKeyActionParams(BaseModel):
    """Parameters for hold key action."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.HOLD_KEY] = ComputerAction.HOLD_KEY
    key: str
    duration: int
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )


class MouseDownActionParams(BaseModel):
    """Parameters for mouse down action."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.MOUSE_DOWN] = ComputerAction.MOUSE_DOWN
    button: ComputerActionMouseButton = Field(default="left")
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )
    x: Optional[int] = None
    """With smooth, and together with y: move here before pressing."""
    y: Optional[int] = None
    smooth: Optional[bool] = None
    """Move the pointer along a curved path instead of jumping."""
    duration_ms: Optional[int] = Field(serialization_alias="durationMs", default=None)
    """How long the smooth movement takes, 50 to 5000 ms. By default it
    depends on the distance. Ignored without smooth."""


class MouseUpActionParams(BaseModel):
    """Parameters for mouse up action."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.MOUSE_UP] = ComputerAction.MOUSE_UP
    button: ComputerActionMouseButton = Field(default="left")
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )


class MoveMouseActionParams(BaseModel):
    """Parameters for move mouse action."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.MOVE_MOUSE] = ComputerAction.MOVE_MOUSE
    x: int = Field(ge=0)
    y: int = Field(ge=0)
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )
    smooth: Optional[bool] = None
    """Move the pointer along a curved path instead of jumping."""
    duration_ms: Optional[int] = Field(serialization_alias="durationMs", default=None)
    """How long the smooth movement takes, 50 to 5000 ms. By default it
    depends on the distance. Ignored without smooth."""


class ScreenshotActionParams(BaseModel):
    """Parameters for screenshot action."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.SCREENSHOT] = ComputerAction.SCREENSHOT


class CursorPositionActionParams(BaseModel):
    """Parameters for reading the desktop cursor position."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.CURSOR_POSITION] = ComputerAction.CURSOR_POSITION
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )


class ScrollActionParams(BaseModel):
    """Parameters for scroll action."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.SCROLL] = ComputerAction.SCROLL
    x: int
    y: int
    keys: Optional[List[str]] = None
    scroll_x: int = Field(serialization_alias="scrollX")
    scroll_y: int = Field(serialization_alias="scrollY")
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )
    smooth: Optional[bool] = None
    """Move the pointer along a curved path instead of jumping."""
    duration_ms: Optional[int] = Field(serialization_alias="durationMs", default=None)
    """How long the smooth movement takes, 50 to 5000 ms. By default it
    depends on the distance. Ignored without smooth."""


class ScrollAtCursorActionParams(BaseModel):
    """Parameters for scrolling without moving the desktop cursor."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.SCROLL] = ComputerAction.SCROLL
    scroll_x: int = Field(serialization_alias="scrollX")
    scroll_y: int = Field(serialization_alias="scrollY")
    keys: Optional[List[str]] = None
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )


class TypeTextActionParams(BaseModel):
    """Parameters for type text action."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.TYPE_TEXT] = ComputerAction.TYPE_TEXT
    text: str
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )
    smooth: Optional[bool] = None
    """Type with uneven, human-like pauses."""
    delay_ms: Optional[int] = Field(serialization_alias="delayMs", default=None)
    """A fixed pause after each character, 0 to 1000 ms. Ignored with smooth."""
    typo_chance: Optional[float] = Field(serialization_alias="typoChance", default=None)
    """The chance per letter or digit, 0 to 0.10, of typing a neighbouring key
    and correcting it. Ignored without smooth."""


class GetClipboardTextActionParams(BaseModel):
    """Parameters for get clipboard text action."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.GET_CLIPBOARD_TEXT] = (
        ComputerAction.GET_CLIPBOARD_TEXT
    )
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )


class PutSelectionTextActionParams(BaseModel):
    """Parameters for put selection text action."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.PUT_SELECTION_TEXT] = (
        ComputerAction.PUT_SELECTION_TEXT
    )
    text: str
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )


class ListWindowsActionParams(BaseModel):
    """Parameters for list windows action."""

    model_config = ConfigDict(use_enum_values=True)

    action: Literal[ComputerAction.LIST_WINDOWS] = ComputerAction.LIST_WINDOWS
    return_screenshot: bool = Field(
        serialization_alias="returnScreenshot", default=False
    )


ComputerActionParams = Union[
    ClickActionParams,
    DragActionParams,
    PressKeysActionParams,
    MoveMouseActionParams,
    ScreenshotActionParams,
    CursorPositionActionParams,
    ScrollActionParams,
    ScrollAtCursorActionParams,
    TypeTextActionParams,
    HoldKeyActionParams,
    MouseDownActionParams,
    MouseUpActionParams,
    GetClipboardTextActionParams,
    PutSelectionTextActionParams,
    ListWindowsActionParams,
]


class ComputerActionResponseDataClipboardText(BaseModel):
    """Data for get clipboard text action."""

    model_config = ConfigDict(populate_by_alias=True)

    clipboard_text: Optional[str] = Field(default=None, alias="clipboardText")


class ComputerActionWindow(BaseModel):
    model_config = ConfigDict(populate_by_alias=True)

    id: str
    name: str
    active: bool


class ComputerActionResponseDataListWindows(BaseModel):
    """Data for list windows action."""

    model_config = ConfigDict(populate_by_alias=True)

    active_window_id: str = Field(default="", alias="activeWindowId")
    windows: List[ComputerActionWindow] = Field(default_factory=list)


class ComputerActionResponseDataCursorPosition(BaseModel):
    """Desktop cursor coordinates in physical screen pixels."""

    x: int
    y: int


ComputerActionResponseData = Union[
    ComputerActionResponseDataCursorPosition,
    ComputerActionResponseDataListWindows,
    ComputerActionResponseDataClipboardText,
]


class ComputerActionResponse(BaseModel):
    """Response from computer action API."""

    model_config = ConfigDict(
        populate_by_alias=True,
    )

    success: bool
    screenshot: Optional[str] = None
    data: Optional[ComputerActionResponseData] = None
    error: Optional[str] = None
    message: Optional[str] = None
