"use client";

export function RotatingPizzaBadge({ className = "" }: { className?: string }) {
  return (
    <div
      className={`relative flex h-24 w-24 items-center justify-center select-none ${className}`}
      aria-hidden="true"
    >
      {/* Slowly rotating outer ring */}
      <svg
        viewBox="0 0 120 120"
        className="animate-badge-spin h-full w-full drop-shadow-xs"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
      >
        <circle
          cx="60"
          cy="60"
          r="54"
          fill="#FFFDF8"
          stroke="#2B2321"
          strokeWidth="3"
        />
        <circle
          cx="60"
          cy="60"
          r="45"
          stroke="#2B2321"
          strokeWidth="1.5"
          strokeDasharray="4 6"
          strokeLinecap="round"
        />
        {/* 8 geometric sparkle dots around the rim */}
        <circle cx="60" cy="11" r="2.6" fill="#2B2321" />
        <circle cx="95" cy="25" r="2.6" fill="#E36538" />
        <circle cx="109" cy="60" r="2.6" fill="#2B2321" />
        <circle cx="95" cy="95" r="2.6" fill="#E36538" />
        <circle cx="60" cy="109" r="2.6" fill="#2B2321" />
        <circle cx="25" cy="95" r="2.6" fill="#E36538" />
        <circle cx="11" cy="60" r="2.6" fill="#2B2321" />
        <circle cx="25" cy="25" r="2.6" fill="#E36538" />
      </svg>

      {/* Crisp geometric pizza slice centered inside */}
      <svg
        viewBox="0 0 64 64"
        className="absolute h-12 w-12"
        fill="none"
        xmlns="http://www.w3.org/2000/svg"
      >
        {/* Golden crust arc */}
        <path
          d="M14 21C24 13 40 13 50 21L46 27C38 21 26 21 18 27L14 21Z"
          fill="#D98B38"
          stroke="#2B2321"
          strokeWidth="2.6"
          strokeLinejoin="round"
        />
        {/* Cheese triangle */}
        <path
          d="M18 26C26 21 38 21 46 26L32 54L18 26Z"
          fill="#F4DC6B"
          stroke="#2B2321"
          strokeWidth="2.6"
          strokeLinejoin="round"
        />
        {/* Toppings */}
        <circle cx="28" cy="31" r="3.4" fill="#D95338" />
        <circle cx="38" cy="33" r="3" fill="#D95338" />
        <circle cx="32" cy="42" r="3.2" fill="#D95338" />
        <ellipse
          cx="34"
          cy="28"
          rx="2.6"
          ry="1.5"
          transform="rotate(-18 34 28)"
          fill="#2F7A4D"
        />
        <ellipse
          cx="28"
          cy="38"
          rx="2.3"
          ry="1.4"
          transform="rotate(24 28 38)"
          fill="#2F7A4D"
        />
      </svg>
    </div>
  );
}

export function DeliveryRiderIllustration({
  className = "",
}: {
  className?: string;
}) {
  return (
    <div className={`animate-rider-slide ${className}`}>
      <div className="animate-rider-float">
        <svg
          viewBox="0 0 360 300"
          className="h-auto w-full drop-shadow-[0_14px_24px_rgba(43,35,33,0.12)]"
          fill="none"
          role="img"
          aria-label="Original illustration of a Twiggy delivery rider on a scooter"
          xmlns="http://www.w3.org/2000/svg"
        >
          {/* Soft grounded shadow */}
          <ellipse cx="182" cy="264" rx="126" ry="14" fill="#2B2321" fillOpacity="0.14" />

          {/* Subtle motion lines */}
          <path
            d="M24 128H64"
            stroke="#2B2321"
            strokeWidth="3.5"
            strokeLinecap="round"
            strokeOpacity="0.45"
          />
          <path
            d="M14 148H48"
            stroke="#2B2321"
            strokeWidth="3.5"
            strokeLinecap="round"
            strokeOpacity="0.3"
          />
          <path
            d="M32 204H70"
            stroke="#2B2321"
            strokeWidth="3"
            strokeLinecap="round"
            strokeOpacity="0.35"
          />

          {/* Trailing warm scarf */}
          <path
            d="M150 95C130 92 114 98 98 109C113 113 130 112 149 107L150 95Z"
            fill="#E36538"
            stroke="#2B2321"
            strokeWidth="3"
            strokeLinejoin="round"
          />

          {/* Rear insulated delivery box */}
          <rect
            x="64"
            y="120"
            width="76"
            height="64"
            rx="14"
            fill="#2B2321"
            stroke="#2B2321"
            strokeWidth="3"
          />
          <rect
            x="72"
            y="128"
            width="60"
            height="12"
            rx="6"
            fill="#F4DC6B"
          />
          {/* Geometric bowl mark on delivery box */}
          <path
            d="M88 156H116C116 165 110 172 102 172C94 172 88 165 88 156Z"
            fill="#FAF6EE"
          />
          <path
            d="M97 147C97 145 99 144 99 142M106 147C106 145 108 144 108 142"
            stroke="#F4DC6B"
            strokeWidth="2.5"
            strokeLinecap="round"
          />

          {/* Rack connecting box to scooter */}
          <path
            d="M86 184V198M124 184V198"
            stroke="#2B2321"
            strokeWidth="4"
            strokeLinecap="round"
          />

          {/* Rider back leg & shoe */}
          <path
            d="M174 166L196 196L187 224"
            stroke="#2B2321"
            strokeWidth="16"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <path
            d="M180 226H206C210 226 213 229 213 233H178V226H180Z"
            fill="#FAF6EE"
            stroke="#2B2321"
            strokeWidth="3"
            strokeLinejoin="round"
          />

          {/* Rider torso (jacket) */}
          <path
            d="M150 105C150 96 158 90 168 90H184C194 90 202 98 202 108V162C202 168 197 173 191 173H157C151 173 146 168 146 162L150 105Z"
            fill="#FFFDF8"
            stroke="#2B2321"
            strokeWidth="3.5"
            strokeLinejoin="round"
          />
          {/* Jacket stripe */}
          <path
            d="M150 132H200"
            stroke="#F4DC6B"
            strokeWidth="9"
          />

          {/* Rider head & rounded helmet */}
          <circle
            cx="183"
            cy="68"
            r="23"
            fill="#F6D5B8"
            stroke="#2B2321"
            strokeWidth="3.2"
          />
          {/* Helmet shell */}
          <path
            d="M158 67C158 51 170 40 185 40C199 40 209 49 211 63H176C167 63 161 65 158 67Z"
            fill="#2B2321"
          />
          {/* Helmet yellow stripe */}
          <path
            d="M172 44C181 42 191 44 199 50"
            stroke="#F4DC6B"
            strokeWidth="4.5"
            strokeLinecap="round"
          />
          {/* Helmet visor */}
          <path
            d="M192 56H212C213 62 211 68 205 70H194L192 56Z"
            fill="#FAF6EE"
            stroke="#2B2321"
            strokeWidth="2.8"
            strokeLinejoin="round"
          />
          {/* Friendly smile */}
          <path
            d="M192 77C195 80 200 80 202 77"
            stroke="#2B2321"
            strokeWidth="2.5"
            strokeLinecap="round"
          />

          {/* Rider arm reaching handlebars */}
          <path
            d="M188 112L224 134L244 134"
            stroke="#2B2321"
            strokeWidth="12"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <path
            d="M188 112L224 134L244 134"
            stroke="#FFFDF8"
            strokeWidth="6"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <circle cx="246" cy="134" r="6" fill="#2B2321" />

          {/* Rear wheel */}
          <circle
            cx="116"
            cy="232"
            r="30"
            fill="#2B2321"
          />
          <circle
            cx="116"
            cy="232"
            r="16"
            fill="#FAF6EE"
          />
          <circle cx="116" cy="232" r="6" fill="#2B2321" />

          {/* Front wheel */}
          <circle
            cx="266"
            cy="232"
            r="30"
            fill="#2B2321"
          />
          <circle
            cx="266"
            cy="232"
            r="16"
            fill="#FAF6EE"
          />
          <circle cx="266" cy="232" r="6" fill="#2B2321" />

          {/* Scooter body & rear fender */}
          <path
            d="M78 214C78 194 96 184 126 184H192C200 184 206 190 206 198V224C206 230 211 234 217 234H236L248 156C249 148 256 142 264 142H272C276 142 279 145 279 149V174C279 180 274 185 268 186L255 234H152C146 214 134 202 116 202C101 202 90 208 84 220L78 214Z"
            fill="#FFFDF8"
            stroke="#2B2321"
            strokeWidth="3.5"
            strokeLinejoin="round"
          />
          {/* Scooter front mudguard */}
          <path
            d="M242 204C254 192 276 192 292 206L284 215C272 205 256 205 247 213L242 204Z"
            fill="#E36538"
            stroke="#2B2321"
            strokeWidth="3"
            strokeLinejoin="round"
          />

          {/* Scooter seat */}
          <path
            d="M140 174H194C199 174 203 178 203 183V186H136V178C136 176 138 174 140 174Z"
            fill="#2B2321"
          />

          {/* Tail light */}
          <rect
            x="76"
            y="196"
            width="10"
            height="12"
            rx="4"
            fill="#E36538"
            stroke="#2B2321"
            strokeWidth="2.2"
          />

          {/* Handlebar stem & headlight */}
          <path
            d="M254 142L247 124H234"
            stroke="#2B2321"
            strokeWidth="4.5"
            strokeLinecap="round"
            strokeLinejoin="round"
          />
          <rect
            x="266"
            y="130"
            width="18"
            height="14"
            rx="7"
            fill="#F4DC6B"
            stroke="#2B2321"
            strokeWidth="3"
          />
          {/* Subtle headlight beam */}
          <path
            d="M288 134L320 124V150L288 140V134Z"
            fill="#FFFDF8"
            fillOpacity="0.65"
          />
        </svg>
      </div>
    </div>
  );
}
